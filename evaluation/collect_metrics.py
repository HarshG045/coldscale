"""
ColdScale — Metrics Collector
Scrapes Prometheus and Kubernetes at experiment end,
saves snapshots for later comparison.
"""

import json
import logging
import os
import time
from datetime import datetime, timezone

import requests

logger = logging.getLogger("coldscale.collect_metrics")

PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")


def query_prometheus(promql: str, timeout: int = 10):
    """Execute an instant PromQL query and return the raw result."""
    try:
        resp = requests.get(
            f"{PROMETHEUS_URL}/api/v1/query",
            params={"query": promql},
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") == "success":
            return data["data"]["result"]
        return []
    except Exception as exc:
        logger.error("Prometheus query failed: %s", exc)
        return []


def query_range(promql: str, start: float, end: float, step: str = "15s"):
    """Execute a range query and return raw results."""
    try:
        resp = requests.get(
            f"{PROMETHEUS_URL}/api/v1/query_range",
            params={"query": promql, "start": start, "end": end, "step": step},
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") == "success":
            return data["data"]["result"]
        return []
    except Exception as exc:
        logger.error("Prometheus range query failed: %s", exc)
        return []


def collect_snapshot(duration_minutes: int = 40, output_dir: str = "evaluation/results"):
    """
    Collect a full metrics snapshot for an experiment run.

    Args:
        duration_minutes: How many minutes of data to capture.
        output_dir: Directory to save results.

    Saves:
        - prometheus_snapshot.json: All key metrics timeseries
        - summary_stats.json: Aggregate statistics
    """
    os.makedirs(output_dir, exist_ok=True)
    end = time.time()
    start = end - (duration_minutes * 60)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    logger.info("Collecting metrics snapshot (last %d minutes)", duration_minutes)

    # Collect timeseries data
    snapshot = {
        "collection_time": datetime.now(timezone.utc).isoformat(),
        "duration_minutes": duration_minutes,
        "rps": query_range(
            "sum(rate(http_requests_total[1m]))", start, end
        ),
        "p95_latency": query_range(
            "histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[1m])) by (le)) * 1000",
            start, end,
        ),
        "pod_count": query_range(
            'count(up{job="coldscale-app"})', start, end
        ),
        "cpu_usage": query_range(
            'sum(rate(container_cpu_usage_seconds_total{container="coldscale-app"}[1m]))',
            start, end,
        ),
        "memory_usage": query_range(
            'sum(container_memory_working_set_bytes{container="coldscale-app"})',
            start, end,
        ),
    }

    # Collect aggregate stats
    rps_values = []
    latency_values = []
    pod_values = []

    for result in snapshot.get("rps", []):
        for ts, val in result.get("values", []):
            try:
                rps_values.append(float(val))
            except (ValueError, TypeError):
                pass

    for result in snapshot.get("p95_latency", []):
        for ts, val in result.get("values", []):
            try:
                latency_values.append(float(val))
            except (ValueError, TypeError):
                pass

    for result in snapshot.get("pod_count", []):
        for ts, val in result.get("values", []):
            try:
                pod_values.append(float(val))
            except (ValueError, TypeError):
                pass

    summary = {
        "timestamp": timestamp,
        "duration_minutes": duration_minutes,
        "rps": {
            "mean": round(sum(rps_values) / len(rps_values), 2) if rps_values else 0,
            "max": round(max(rps_values), 2) if rps_values else 0,
            "min": round(min(rps_values), 2) if rps_values else 0,
        },
        "p95_latency_ms": {
            "mean": round(sum(latency_values) / len(latency_values), 2) if latency_values else 0,
            "max": round(max(latency_values), 2) if latency_values else 0,
            "p95_violations": sum(1 for v in latency_values if v > 500),
        },
        "pods": {
            "mean": round(sum(pod_values) / len(pod_values), 2) if pod_values else 0,
            "max": int(max(pod_values)) if pod_values else 0,
            "min": int(min(pod_values)) if pod_values else 0,
        },
        "total_cost_usd": round(
            (sum(pod_values) / len(pod_values) if pod_values else 1)
            * 0.048
            * (duration_minutes / 60),
            4,
        ),
    }

    # Save files
    snapshot_path = os.path.join(output_dir, "prometheus_snapshot.json")
    summary_path = os.path.join(output_dir, "summary_stats.json")

    with open(snapshot_path, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2)
    logger.info("Saved snapshot to %s", snapshot_path)

    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    logger.info("Saved summary to %s", summary_path)

    return summary


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(description="ColdScale metrics collector")
    parser.add_argument(
        "--duration", type=int, default=40, help="Minutes of data to collect"
    )
    parser.add_argument(
        "--output", type=str, default="evaluation/results", help="Output directory"
    )
    args = parser.parse_args()

    result = collect_snapshot(
        duration_minutes=args.duration, output_dir=args.output
    )
    print(json.dumps(result, indent=2))
