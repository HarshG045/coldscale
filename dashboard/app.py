"""
ColdScale — Dashboard Server
Flask + Flask-SocketIO server providing the control dashboard UI.
Reads live data from Prometheus, Kubernetes, and local log files.
"""

import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

from flask import Flask, jsonify, render_template, request
from flask_socketio import SocketIO

# ---------------------------------------------------------------------------
# Add project root to path so we can import scaler modules
# ---------------------------------------------------------------------------
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, PROJECT_ROOT)

from scaler.config import (
    COLD_START_FILE,
    DECISIONS_LOG,
    PREDICTIONS_LOG,
    PROMETHEUS_URL,
    K8S_NAMESPACE,
    K8S_DEPLOYMENT,
    MIN_PODS,
    MAX_PODS,
    SLA_THRESHOLD_MS,
    SCALE_COOLDOWN_SEC,
    ENGINE_INTERVAL_SEC,
    CAPACITY_PER_POD_RPS,
    COST_PER_POD_HOUR,
)
from scaler.prometheus_client import MetricsClient
from scaler.cost_model import CostModel
from scaler.predictor import WorkloadPredictor

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("coldscale.dashboard")

# ---------------------------------------------------------------------------
# Flask app setup
# ---------------------------------------------------------------------------
app = Flask(
    __name__,
    template_folder=os.path.join(os.path.dirname(__file__), "templates"),
    static_folder=os.path.join(os.path.dirname(__file__), "static"),
)
app.config["SECRET_KEY"] = "coldscale-dashboard-secret"
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

# ---------------------------------------------------------------------------
# Shared state
# ---------------------------------------------------------------------------
metrics_client = MetricsClient(prometheus_url=PROMETHEUS_URL)
cost_model = CostModel()

# Process tracking
processes = {
    "engine": None,     # subprocess.Popen
    "locust": None,     # subprocess.Popen
}

# Runtime config (mutable)
runtime_config = {
    "min_pods": MIN_PODS,
    "max_pods": MAX_PODS,
    "sla_threshold_ms": SLA_THRESHOLD_MS,
    "cooldown_sec": SCALE_COOLDOWN_SEC,
    "engine_interval_sec": ENGINE_INTERVAL_SEC,
    "capacity_per_pod_rps": CAPACITY_PER_POD_RPS,
    "prometheus_url": PROMETHEUS_URL,
    "k8s_namespace": K8S_NAMESPACE,
    "k8s_deployment": K8S_DEPLOYMENT,
}


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------
def _is_process_running(name: str) -> bool:
    """Check if a tracked subprocess is still alive."""
    proc = processes.get(name)
    if proc is None:
        return False
    return proc.poll() is None


def _read_decisions(limit: int = 50) -> list:
    """Read the last N decision log entries."""
    path = os.path.join(PROJECT_ROOT, DECISIONS_LOG)
    entries = []
    try:
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return entries[-limit:]
    except OSError:
        return []


def _read_cold_start() -> dict:
    """Read cold start measurement data."""
    path = os.path.join(PROJECT_ROOT, COLD_START_FILE)
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except (OSError, json.JSONDecodeError):
        pass
    return {"mean": 0, "std_dev": 0, "p95": 45.0, "all_values": [], "timestamp": None}


def _get_pods_list() -> list:
    """Get list of pods from Kubernetes."""
    try:
        from kubernetes import client as k8s_client, config as k8s_config
        try:
            k8s_config.load_incluster_config()
        except k8s_config.ConfigException:
            k8s_config.load_kube_config()

        v1 = k8s_client.CoreV1Api()
        pods = v1.list_namespaced_pod(
            namespace=runtime_config["k8s_namespace"],
            label_selector=f"app={runtime_config['k8s_deployment']}",
        )
        result = []
        for pod in pods.items:
            ready = False
            if pod.status and pod.status.conditions:
                for cond in pod.status.conditions:
                    if cond.type == "Ready" and cond.status == "True":
                        ready = True

            age = ""
            if pod.metadata.creation_timestamp:
                delta = datetime.now(timezone.utc) - pod.metadata.creation_timestamp
                minutes = int(delta.total_seconds() / 60)
                age = f"{minutes}m"

            result.append({
                "name": pod.metadata.name,
                "status": pod.status.phase if pod.status else "Unknown",
                "ready": ready,
                "age": age,
                "cpu_usage": "N/A",
            })
        return result
    except Exception as exc:
        logger.error("Failed to list pods: %s", exc)
        return []


def _read_comparison() -> dict:
    """Read comparison results if they exist."""
    results_dir = os.path.join(PROJECT_ROOT, "evaluation", "results")
    comparison_files = []
    try:
        if os.path.exists(results_dir):
            for f in os.listdir(results_dir):
                if f.startswith("comparison_") and f.endswith("_summary.json"):
                    comparison_files.append(os.path.join(results_dir, f))
    except OSError:
        pass

    if comparison_files:
        latest = sorted(comparison_files)[-1]
        try:
            with open(latest, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            pass

    return {"comparison": [], "message": "No comparison data available. Run experiments first."}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Serve the main dashboard page."""
    return render_template("index.html")


@app.route("/api/metrics")
def api_metrics():
    """Return current live metrics."""
    rps = metrics_client.get_current_rps()
    pod_count = metrics_client.get_current_pod_count()
    p95_latency = metrics_client.get_p95_latency_ms()
    sla_violations = metrics_client.get_sla_violation_rate()
    cost_total = cost_model.running_total(os.path.join(PROJECT_ROOT, DECISIONS_LOG))

    # Get MAPE from predictions log
    mape = None
    pred_path = os.path.join(PROJECT_ROOT, PREDICTIONS_LOG)
    try:
        if os.path.exists(pred_path):
            predictor = WorkloadPredictor()
            mape = predictor.get_mape()
    except Exception:
        pass

    return jsonify({
        "rps": rps,
        "pod_count": pod_count,
        "p95_latency_ms": p95_latency,
        "cost_total": round(cost_total, 4),
        "sla_violations": sla_violations,
        "mape": mape,
        "engine_status": "running" if _is_process_running("engine") else "stopped",
        "hpa_status": "unknown",
        "locust_status": "running" if _is_process_running("locust") else "idle",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


@app.route("/api/decisions")
def api_decisions():
    """Return last 50 scaling decisions."""
    entries = _read_decisions(50)
    return jsonify(entries)


@app.route("/api/pods")
def api_pods():
    """Return list of pods with status."""
    pods = _get_pods_list()
    return jsonify(pods)


@app.route("/api/comparison")
def api_comparison():
    """Return HPA vs ColdScale comparison data."""
    data = _read_comparison()
    return jsonify(data)


@app.route("/api/coldstart")
def api_coldstart():
    """Return cold start measurement data."""
    data = _read_cold_start()
    return jsonify(data)


@app.route("/api/control", methods=["POST"])
def api_control():
    """Handle control commands from the dashboard."""
    body = request.get_json(force=True)
    action = body.get("action", "")

    logger.info("Control action: %s (params: %s)", action, body)

    # ----- Engine controls -----
    if action == "start_engine":
        if _is_process_running("engine"):
            return jsonify({"status": "already_running"})
        try:
            log_dir = os.path.join(PROJECT_ROOT, "logs")
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, "engine.log"), "a", encoding="utf-8") as f:
                proc = subprocess.Popen(
                    [sys.executable, "-u", "-m", "scaler.scaling_engine"],
                    cwd=PROJECT_ROOT,
                    stdout=f,
                    stderr=subprocess.STDOUT,
                )
            processes["engine"] = proc
            return jsonify({"status": "started", "pid": proc.pid})
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 500

    elif action == "stop_engine":
        proc = processes.get("engine")
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            processes["engine"] = None
            return jsonify({"status": "stopped"})
        return jsonify({"status": "not_running"})

    # ----- HPA controls -----
    elif action == "start_hpa":
        try:
            subprocess.run(
                ["kubectl", "apply", "-f", "k8s/hpa-baseline.yaml"],
                cwd=PROJECT_ROOT, check=True, capture_output=True,
            )
            return jsonify({"status": "hpa_enabled"})
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 500

    elif action == "stop_hpa":
        try:
            subprocess.run(
                ["kubectl", "delete", "hpa", "coldscale-hpa", "--ignore-not-found"],
                cwd=PROJECT_ROOT, check=True, capture_output=True,
            )
            return jsonify({"status": "hpa_disabled"})
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 500

    # ----- Locust controls -----
    elif action == "start_locust":
        if _is_process_running("locust"):
            return jsonify({"status": "already_running"})

        scenario = body.get("scenario", "spike")
        users = body.get("users", 50)
        spawn_rate = body.get("spawn_rate", 5)
        host = body.get("host", "http://localhost:8000")
        duration = body.get("duration", "40m")

        try:
            cmd = [
                sys.executable, "-u", "-m", "locust",
                "-f", f"load_test/scenarios/{scenario}.py",
                "-f", "load_test/locustfile.py",
                "--host", host,
                "--headless",
                "--users", str(users),
                "--spawn-rate", str(spawn_rate),
                "--run-time", str(duration),
            ]
            log_dir = os.path.join(PROJECT_ROOT, "logs")
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, "locust.log"), "a", encoding="utf-8") as f:
                proc = subprocess.Popen(
                    cmd, cwd=PROJECT_ROOT,
                    stdout=f, stderr=subprocess.STDOUT,
                )
            processes["locust"] = proc
            return jsonify({"status": "started", "pid": proc.pid})
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 500

    elif action == "stop_locust":
        proc = processes.get("locust")
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            processes["locust"] = None
            return jsonify({"status": "stopped"})
        return jsonify({"status": "not_running"})

    # ----- Config updates -----
    elif action == "save_config":
        config = body.get("config", {})
        for key, value in config.items():
            if key in runtime_config:
                runtime_config[key] = value
        logger.info("Config updated: %s", runtime_config)
        return jsonify({"status": "saved", "config": runtime_config})

    elif action == "test_connection":
        url = body.get("prometheus_url", runtime_config["prometheus_url"])
        try:
            import requests as req
            resp = req.get(f"{url}/api/v1/status/config", timeout=5)
            if resp.status_code == 200:
                return jsonify({"status": "connected"})
            return jsonify({"status": "failed", "code": resp.status_code})
        except Exception as exc:
            return jsonify({"status": "failed", "message": str(exc)})

    # ----- Cold start measurement -----
    elif action == "run_coldstart":
        def run_measurement():
            try:
                from scaler.cold_start import ColdStartMeasurer
                measurer = ColdStartMeasurer()
                n = body.get("iterations", 20)
                result = measurer.run_measurements(n=n, gap_seconds=30)
                socketio.emit("coldstart_result", result)
            except Exception as exc:
                socketio.emit("coldstart_result", {"error": str(exc)})

        thread = threading.Thread(target=run_measurement, daemon=True)
        thread.start()
        return jsonify({"status": "measurement_started"})

    # ----- Danger zone -----
    elif action == "clear_decisions":
        path = os.path.join(PROJECT_ROOT, DECISIONS_LOG)
        try:
            if os.path.exists(path):
                os.remove(path)
            return jsonify({"status": "cleared"})
        except OSError as exc:
            return jsonify({"status": "error", "message": str(exc)}), 500

    elif action == "clear_predictions":
        path = os.path.join(PROJECT_ROOT, PREDICTIONS_LOG)
        try:
            if os.path.exists(path):
                os.remove(path)
            return jsonify({"status": "cleared"})
        except OSError as exc:
            return jsonify({"status": "error", "message": str(exc)}), 500

    elif action == "kill_all":
        for name in list(processes.keys()):
            proc = processes.get(name)
            if proc and proc.poll() is None:
                proc.kill()
                processes[name] = None
        return jsonify({"status": "all_killed"})

    elif action == "trigger_spike":
        # Quick spike: start locust with high users for 2 minutes
        if _is_process_running("locust"):
            return jsonify({"status": "locust_already_running"})
        try:
            host = body.get("host", "http://localhost:8000")
            cmd = [
                sys.executable, "-u", "-m", "locust",
                "-f", "load_test/locustfile.py",
                "--host", host,
                "--headless",
                "--users", "100",
                "--spawn-rate", "50",
                "--run-time", "2m",
            ]
            log_dir = os.path.join(PROJECT_ROOT, "logs")
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, "locust.log"), "a", encoding="utf-8") as f:
                proc = subprocess.Popen(
                    cmd, cwd=PROJECT_ROOT,
                    stdout=f, stderr=subprocess.STDOUT,
                )
            processes["locust"] = proc
            return jsonify({"status": "spike_triggered", "pid": proc.pid})
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 500

    else:
        return jsonify({"status": "unknown_action", "action": action}), 400


# ---------------------------------------------------------------------------
# Demo App Proxy & Frontend serving (Bypasses ngrok free tier tunnel limits)
# ---------------------------------------------------------------------------
DEMO_APP_LOCAL_URL = "http://127.0.0.1:8001"

@app.route("/demo")
def serve_demo_index():
    """Serve the demo app's frontend index.html."""
    demo_index_path = os.path.abspath(os.path.join(PROJECT_ROOT, "demo_app", "frontend", "index.html"))
    if not os.path.exists(demo_index_path):
        return "Demo app frontend index.html not found", 404
    
    with open(demo_index_path, "r", encoding="utf-8") as f:
        html_content = f.read()
    return html_content


@app.route("/css/style.css")
def serve_demo_css():
    """Serve the CSS file for the demo app."""
    css_path = os.path.abspath(os.path.join(PROJECT_ROOT, "demo_app", "frontend", "css", "style.css"))
    if not os.path.exists(css_path):
        return "CSS not found", 404
    from flask import send_file
    return send_file(css_path, mimetype="text/css")


@app.route("/js/app.js")
def serve_demo_js():
    """Serve the JS file for the demo app."""
    js_path = os.path.abspath(os.path.join(PROJECT_ROOT, "demo_app", "frontend", "js", "app.js"))
    if not os.path.exists(js_path):
        return "JS not found", 404
    from flask import send_file
    return send_file(js_path, mimetype="application/javascript")


@app.route("/api/data", methods=["GET", "POST"])
@app.route("/api/heavy", methods=["GET", "POST"])
@app.route("/api/ml-inference", methods=["GET", "POST"])
@app.route("/api/spike", methods=["GET", "POST"])
@app.route("/api/process", methods=["GET", "POST"])
@app.route("/api/background-task", methods=["GET", "POST"])
@app.route("/api/status", methods=["GET", "POST"])
def proxy_demo_api():
    """Proxy API requests to the running demo app container."""
    import requests as req
    path = request.path
    url = f"{DEMO_APP_LOCAL_URL}{path}"
    
    # Forward query parameters
    params = request.args
    
    try:
        # Build headers to forward, omitting Host
        headers = {k: v for k, v in request.headers if k.lower() not in ("host")}
        
        if request.method == "POST":
            # Forward post data
            data = request.get_json(silent=True) or request.form or request.data
            resp = req.post(url, json=data, params=params, headers=headers, timeout=10)
        else:
            resp = req.get(url, params=params, headers=headers, timeout=10)
        
        # Build response to return to client
        response_headers = {
            k: v for k, v in resp.headers.items() 
            if k.lower() not in ("content-encoding", "transfer-encoding", "connection", "content-length")
        }
        return (resp.content, resp.status_code, response_headers)
    except Exception as exc:
        logger.error("Failed to proxy request to demo app endpoint %s: %s", path, exc)
        return jsonify({"status": "error", "message": f"Proxy error: {str(exc)}"}), 502


# ---------------------------------------------------------------------------
# SocketIO — Live metrics push
# ---------------------------------------------------------------------------
def metrics_background_thread():
    """Emit live metrics to all connected clients every 5 seconds."""
    while True:
        try:
            rps = metrics_client.get_current_rps()
            pod_count = metrics_client.get_current_pod_count()
            p95_latency = metrics_client.get_p95_latency_ms()
            sla_violations = metrics_client.get_sla_violation_rate()
            cost_total = cost_model.running_total(
                os.path.join(PROJECT_ROOT, DECISIONS_LOG)
            )

            # Get latest prediction from decisions
            decisions = _read_decisions(1)
            predicted_rps = decisions[-1]["predicted_rps"] if decisions else 0

            mape = None
            try:
                predictor = WorkloadPredictor()
                mape = predictor.get_mape()
            except Exception:
                pass

            data = {
                "rps": rps,
                "predicted_rps": predicted_rps,
                "pod_count": pod_count,
                "p95_latency_ms": p95_latency,
                "cost_total": round(cost_total, 4),
                "sla_violations": sla_violations,
                "mape": mape,
                "engine_status": "running" if _is_process_running("engine") else "stopped",
                "locust_status": "running" if _is_process_running("locust") else "idle",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            socketio.emit("metrics_update", data)
        except Exception as exc:
            logger.error("Metrics background error: %s", exc)

        time.sleep(5)


@socketio.on("connect")
def handle_connect():
    logger.info("Client connected")


@socketio.on("disconnect")
def handle_disconnect():
    logger.info("Client disconnected")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    # Start background metrics thread
    bg_thread = threading.Thread(target=metrics_background_thread, daemon=True)
    bg_thread.start()

    logger.info("ColdScale Dashboard starting on http://localhost:5000")
    logger.info("Configured target deployment: %s in namespace: %s", K8S_DEPLOYMENT, K8S_NAMESPACE)
    socketio.run(app, host="0.0.0.0", port=5000, debug=False, allow_unsafe_werkzeug=True)
