"""
ColdScale — Scaling Engine
Main autoscaling loop that orchestrates metrics collection,
prediction, cost analysis, and Kubernetes scaling decisions.
"""

import json
import logging
import math
import os
import time
from datetime import datetime, timezone
from typing import Optional

from scaler.cold_start import ColdStartMeasurer
from scaler.config import (
    ANTI_OSCILLATION_WINDOW_SEC,
    CAPACITY_PER_POD_RPS,
    DECISIONS_LOG,
    ENGINE_INTERVAL_SEC,
    K8S_DEPLOYMENT,
    K8S_NAMESPACE,
    MAX_PODS,
    MIN_PODS,
    PROMETHEUS_URL,
    SCALE_COOLDOWN_SEC,
    SCALING_EVENTS_LOG,
    SCALING_MODE,
    SLA_THRESHOLD_MS,
)
from scaler.cost_model import CostModel
from scaler.predictor import WorkloadPredictor
from scaler.prometheus_client import MetricsClient
from scaler.sla_tracker import SLATracker

logger = logging.getLogger("coldscale.scaling_engine")


def _load_k8s_config():
    """Load Kubernetes configuration — in-cluster first, then kubeconfig."""
    from kubernetes import config as k8s_config
    try:
        k8s_config.load_incluster_config()
    except k8s_config.ConfigException:
        k8s_config.load_kube_config()


class ScalingEngine:
    """
    Core autoscaling loop.
    Runs every ENGINE_INTERVAL_SEC seconds, predicting traffic and
    pre-scaling pods based on cold start awareness.
    """

    def __init__(self):
        self.metrics_client = MetricsClient(prometheus_url=PROMETHEUS_URL)
        self.predictor = WorkloadPredictor(retrain_interval_minutes=10)
        self.cost_model = CostModel()
        self.cold_start = ColdStartMeasurer()
        self.sla_tracker = SLATracker()

        # Scaling mode
        self.mode = SCALING_MODE  # 'aggressive', 'safe', 'balanced'

        # State
        self.last_scale_time: Optional[datetime] = None
        self.stable_cycles = 0  # Consecutive cycles with no scale-up needed
        self.running = False

        # Anti-oscillation: track recent scaling events (timestamps + directions)
        self._recent_scale_events: list = []  # [{time, direction}]

        # Ensure log directory exists
        log_dir = os.path.dirname(DECISIONS_LOG)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)

        logger.info(
            "ScalingEngine initialized (mode=%s, anti_oscillation=%ds)",
            self.mode, ANTI_OSCILLATION_WINDOW_SEC,
        )

    # ------------------------------------------------------------------
    # Kubernetes scaling
    # ------------------------------------------------------------------
    def _scale_deployment(self, target_replicas: int) -> bool:
        """Patch the deployment to the desired replica count."""
        try:
            _load_k8s_config()
            from kubernetes import client as k8s_client
            api = k8s_client.AppsV1Api()
            body = {"spec": {"replicas": target_replicas}}
            api.patch_namespaced_deployment_scale(
                name=K8S_DEPLOYMENT,
                namespace=K8S_NAMESPACE,
                body=body,
            )
            logger.info("Scaled %s to %d replicas", K8S_DEPLOYMENT, target_replicas)
            return True
        except Exception as exc:
            logger.error("Failed to scale deployment: %s", exc)
            return False

    def _get_k8s_pod_count(self) -> int:
        """Get current pod count directly from Kubernetes API."""
        try:
            _load_k8s_config()
            from kubernetes import client as k8s_client
            api = k8s_client.AppsV1Api()
            dep = api.read_namespaced_deployment(
                name=K8S_DEPLOYMENT, namespace=K8S_NAMESPACE
            )
            return dep.status.ready_replicas or dep.spec.replicas or 1
        except Exception as exc:
            logger.error("Failed to read k8s pod count: %s", exc)
            return 1

    # ------------------------------------------------------------------
    # Decision logging
    # ------------------------------------------------------------------
    def _log_decision(self, entry: dict) -> None:
        """Append a decision entry as a JSON line to the decisions log."""
        try:
            with open(DECISIONS_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as exc:
            logger.error("Failed to write decision log: %s", exc)

    # ------------------------------------------------------------------
    # Cooldown check
    # ------------------------------------------------------------------
    def _is_cooldown_active(self) -> bool:
        """Check if we are within the cooldown period."""
        if self.last_scale_time is None:
            return False
        elapsed = (datetime.now(timezone.utc) - self.last_scale_time).total_seconds()
        # Mode-aware cooldown
        cooldown = SCALE_COOLDOWN_SEC
        if self.mode == "aggressive":
            cooldown = max(30, SCALE_COOLDOWN_SEC // 2)  # Shorter cooldown
        elif self.mode == "safe":
            cooldown = int(SCALE_COOLDOWN_SEC * 1.5)  # Longer cooldown

        if elapsed < cooldown:
            logger.debug(
                "Cooldown active: %.0fs remaining (mode=%s)",
                cooldown - elapsed, self.mode,
            )
            return True
        return False

    def _is_oscillating(self) -> bool:
        """
        Detect oscillation: if we've had 3+ direction changes
        in the anti-oscillation window, suppress scaling.
        """
        now = time.time()
        cutoff = now - ANTI_OSCILLATION_WINDOW_SEC
        # Prune old events
        self._recent_scale_events = [
            e for e in self._recent_scale_events if e["time"] > cutoff
        ]
        if len(self._recent_scale_events) < 3:
            return False
        # Count direction changes
        directions = [e["direction"] for e in self._recent_scale_events]
        changes = sum(
            1 for i in range(1, len(directions))
            if directions[i] != directions[i - 1]
        )
        is_osc = changes >= 3
        if is_osc:
            logger.warning(
                "OSCILLATION detected: %d direction changes in %ds window",
                changes, ANTI_OSCILLATION_WINDOW_SEC,
            )
        return is_osc

    # ------------------------------------------------------------------
    # Single decision cycle
    # ------------------------------------------------------------------
    def _run_cycle(self) -> None:
        """Execute one autoscaling decision cycle."""
        now = datetime.now(timezone.utc)

        # Step 1: Fetch current metrics
        rps = self.metrics_client.get_current_rps()
        pod_count = self._get_k8s_pod_count()
        p95_latency = self.metrics_client.get_p95_latency_ms()

        logger.info(
            "Cycle: rps=%.2f pods=%d p95=%.2fms",
            rps, pod_count, p95_latency,
        )

        # Step 2: Fetch timeseries for Prophet
        timeseries = self.metrics_client.get_timeseries(minutes=60)

        # Step 3: Retrain if needed
        if self.predictor.should_retrain() and len(timeseries) >= 20:
            success = self.predictor.train(timeseries)
            if success:
                logger.info("Prophet model retrained successfully")
            else:
                logger.warning("Prophet retraining failed")

        # Step 4: Compute lookahead window
        lookahead = self.cold_start.compute_lookahead()

        # Step 5: Predict future RPS
        predicted_rps = self.predictor.predict(int(lookahead))

        # Step 6: Log actual vs predicted for MAPE
        if rps > 0:
            self.predictor.log_prediction(predicted=predicted_rps, actual=rps)

        mape = self.predictor.get_mape()

        # Step 7: Calculate pods needed
        target_rps = max(predicted_rps, rps)
        if target_rps > 0:
            pods_needed = math.ceil(target_rps / CAPACITY_PER_POD_RPS)
        else:
            pods_needed = pod_count  # No prediction → hold

        # Step 8: Clamp to bounds
        pods_needed = max(MIN_PODS, min(MAX_PODS, pods_needed))

        # Step 9: Check cooldown and oscillation
        cooldown_active = self._is_cooldown_active()
        oscillating = self._is_oscillating()

        # Step 10: Determine decision (mode-aware)
        decision = "HOLD"
        reason = "No action needed"

        # Mode-specific thresholds
        if self.mode == "aggressive":
            surge_threshold = 1.10  # 10% increase triggers scale-up
            sla_trigger_pct = 0.70  # trigger earlier
            stable_cycles_needed = 3
        elif self.mode == "safe":
            surge_threshold = 1.30  # 30% increase needed
            sla_trigger_pct = 0.90  # trigger later
            stable_cycles_needed = 8
        else:  # balanced
            surge_threshold = 1.20
            sla_trigger_pct = 0.80
            stable_cycles_needed = 5

        if cooldown_active:
            decision = "HOLD"
            reason = "Cooldown active"
        elif oscillating:
            decision = "HOLD"
            reason = "Anti-oscillation: suppressing rapid scaling"
        elif pods_needed > pod_count:
            # Scale-up conditions
            demand_surge = predicted_rps > rps * surge_threshold
            reactive_scale_up = rps > pod_count * CAPACITY_PER_POD_RPS
            justified = self.cost_model.is_scale_justified(
                pod_count, pods_needed, max(predicted_rps, rps), p95_latency
            )
            if (demand_surge or reactive_scale_up) and justified:
                decision = "SCALE_UP"
                if demand_surge:
                    reason = (
                        f"Predicted RPS {predicted_rps:.1f} > current {rps:.1f} "
                        f"(+{((predicted_rps/max(rps,0.01))-1)*100:.0f}%), "
                        f"need {pods_needed} pods [mode={self.mode}]"
                    )
                else:
                    reason = (
                        f"Reactive Scale-Up: current RPS {rps:.1f} exceeds "
                        f"capacity of {pod_count} pods ({pod_count * CAPACITY_PER_POD_RPS} RPS) [mode={self.mode}]"
                    )
                self.stable_cycles = 0
            elif p95_latency > SLA_THRESHOLD_MS * sla_trigger_pct:
                decision = "SCALE_UP"
                reason = (
                    f"P95 latency {p95_latency:.0f}ms approaching "
                    f"SLA threshold {SLA_THRESHOLD_MS}ms [mode={self.mode}]"
                )
                self.stable_cycles = 0
            else:
                reason = "Scale-up conditions not met"

        elif pods_needed < pod_count:
            # Scale-down conditions
            self.stable_cycles += 1
            if (
                p95_latency < SLA_THRESHOLD_MS * 0.7
                and self.stable_cycles >= stable_cycles_needed
            ):
                decision = "SCALE_DOWN"
                reason = (
                    f"P95 {p95_latency:.0f}ms well below SLA, "
                    f"stable for {self.stable_cycles} cycles, "
                    f"reducing to {pods_needed} pods [mode={self.mode}]"
                )
            else:
                reason = (
                    f"Scale-down pending: stable_cycles={self.stable_cycles}/5, "
                    f"p95={p95_latency:.0f}ms"
                )
        else:
            self.stable_cycles += 1
            reason = f"At optimal count ({pod_count} pods)"

        # Step 11: Execute scaling action
        target_pods = pod_count
        if decision in ("SCALE_UP", "SCALE_DOWN"):
            target_pods = pods_needed
            success = self._scale_deployment(target_pods)
            if success:
                self.last_scale_time = datetime.now(timezone.utc)
                # Track for anti-oscillation
                direction = "up" if decision == "SCALE_UP" else "down"
                self._recent_scale_events.append({
                    "time": time.time(),
                    "direction": direction,
                })
                logger.info("Executed %s: %d → %d pods", decision, pod_count, target_pods)
            else:
                decision = "HOLD"
                reason = f"Scaling failed: {reason}"
                target_pods = pod_count

        # Step 12: Track SLA
        sla_violation = self.sla_tracker.record_check(
            p95_latency_ms=p95_latency,
            pod_count=pod_count,
            rps=rps,
        )

        # Step 13: Calculate cost delta
        cost_delta = self.cost_model.cost_delta(pod_count, target_pods)

        # Step 14: Detect anomaly
        is_anomaly = self.predictor.detect_anomaly(rps)
        trend = self.predictor.get_trend()

        # Step 13: Log decision
        entry = {
            "timestamp": now.isoformat(),
            "current_rps": round(rps, 2),
            "predicted_rps": round(predicted_rps, 2),
            "current_pods": pod_count,
            "target_pods": target_pods,
            "decision": decision,
            "reason": reason,
            "cost_delta": cost_delta,
            "p95_latency_ms": round(p95_latency, 2),
            "lookahead_sec": round(lookahead, 1),
            "predictor_mape": mape,
            "scaling_mode": self.mode,
            "is_anomaly": is_anomaly,
            "trend": trend,
            "sla_violation": sla_violation is not None,
        }
        self._log_decision(entry)

        logger.info(
            "Decision: %s | pods %d→%d | pred_rps=%.1f | reason=%s",
            decision, pod_count, target_pods, predicted_rps, reason,
        )

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------
    def run(self) -> None:
        """
        Main autoscaling loop. Runs indefinitely, executing
        a decision cycle every ENGINE_INTERVAL_SEC seconds.
        """
        self.running = True
        logger.info(
            "ScalingEngine starting (interval=%ds, cooldown=%ds, "
            "pods=%d–%d, SLA=%dms)",
            ENGINE_INTERVAL_SEC,
            SCALE_COOLDOWN_SEC,
            MIN_PODS,
            MAX_PODS,
            SLA_THRESHOLD_MS,
        )

        while self.running:
            try:
                self._run_cycle()
            except Exception as exc:
                logger.error("Cycle failed: %s", exc, exc_info=True)

            time.sleep(ENGINE_INTERVAL_SEC)

    def stop(self) -> None:
        """Signal the engine to stop after the current cycle."""
        logger.info("ScalingEngine stop requested")
        self.running = False


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    engine = ScalingEngine()
    try:
        engine.run()
    except KeyboardInterrupt:
        logger.info("Engine interrupted by user")
        engine.stop()
