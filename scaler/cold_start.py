"""
ColdScale — Cold Start Measurement Module
Measures pod startup time by scaling a deployment and timing
until the new pod reaches Ready=True.
"""

import json
import logging
import os
import statistics
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional

import numpy as np

from scaler.config import COLD_START_FILE, K8S_DEPLOYMENT, K8S_NAMESPACE

logger = logging.getLogger("coldscale.cold_start")


def _load_k8s_config():
    """Load Kubernetes configuration — in-cluster first, then kubeconfig."""
    from kubernetes import config as k8s_config

    try:
        k8s_config.load_incluster_config()
        logger.info("Loaded in-cluster Kubernetes config")
    except k8s_config.ConfigException:
        try:
            k8s_config.load_kube_config()
            logger.info("Loaded kubeconfig from default location")
        except k8s_config.ConfigException as exc:
            logger.error("Cannot load Kubernetes config: %s", exc)
            raise


class ColdStartMeasurer:
    """Measures pod cold start time by scaling and observing readiness."""

    def __init__(self):
        _load_k8s_config()
        from kubernetes import client as k8s_client

        self.apps_api = k8s_client.AppsV1Api()
        self.core_api = k8s_client.CoreV1Api()
        self.namespace = K8S_NAMESPACE
        self.deployment = K8S_DEPLOYMENT

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _get_current_replicas(self) -> int:
        """Return the current spec.replicas for the deployment."""
        try:
            dep = self.apps_api.read_namespaced_deployment(
                name=self.deployment, namespace=self.namespace
            )
            return dep.spec.replicas or 1
        except Exception as exc:
            logger.error("Failed to read deployment replicas: %s", exc)
            return 1

    def _get_ready_pod_names(self) -> set:
        """Return set of pod names that have Ready=True."""
        try:
            pods = self.core_api.list_namespaced_pod(
                namespace=self.namespace,
                label_selector=f"app={self.deployment}",
            )
            ready = set()
            for pod in pods.items:
                if pod.status and pod.status.conditions:
                    for cond in pod.status.conditions:
                        if cond.type == "Ready" and cond.status == "True":
                            ready.add(pod.metadata.name)
            return ready
        except Exception as exc:
            logger.error("Failed to list pods: %s", exc)
            return set()

    def _scale_deployment(self, replicas: int) -> bool:
        """Patch the deployment to the desired replica count."""
        try:
            body = {"spec": {"replicas": replicas}}
            self.apps_api.patch_namespaced_deployment_scale(
                name=self.deployment,
                namespace=self.namespace,
                body=body,
            )
            logger.info("Scaled %s to %d replicas", self.deployment, replicas)
            return True
        except Exception as exc:
            logger.error("Failed to scale deployment: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def measure_once(self) -> float:
        """
        Measure a single cold start duration.

        1. Record existing ready pods
        2. Scale +1 replica
        3. Poll every 500ms until a new pod becomes Ready
        4. Scale back down
        5. Return duration in seconds
        """
        original_replicas = self._get_current_replicas()
        existing_pods = self._get_ready_pod_names()
        target_replicas = original_replicas + 1

        logger.info(
            "Measuring cold start: %d → %d replicas (existing pods: %s)",
            original_replicas,
            target_replicas,
            existing_pods,
        )

        t0 = time.monotonic()

        if not self._scale_deployment(target_replicas):
            logger.error("Scale-up failed, returning -1")
            return -1.0

        # Poll until a new pod is Ready
        max_wait = 300  # 5 minute timeout
        poll_interval = 0.5
        elapsed = 0.0

        while elapsed < max_wait:
            time.sleep(poll_interval)
            elapsed = time.monotonic() - t0

            current_ready = self._get_ready_pod_names()
            new_pods = current_ready - existing_pods

            if new_pods:
                duration = time.monotonic() - t0
                logger.info(
                    "New pod(s) ready: %s — cold start = %.2fs",
                    new_pods,
                    duration,
                )
                # Scale back down
                self._scale_deployment(original_replicas)
                return round(duration, 3)

        # Timeout — scale back down anyway
        logger.warning("Cold start measurement timed out after %ds", max_wait)
        self._scale_deployment(original_replicas)
        return -1.0

    def run_measurements(
        self, n: int = 20, gap_seconds: int = 30
    ) -> Dict:
        """
        Run n cold start measurements with a gap between each.

        Returns dict with: mean, std_dev, p95, all_values, timestamp
        Saves results to COLD_START_FILE.
        """
        logger.info("Starting %d cold start measurements (gap=%ds)", n, gap_seconds)
        values: List[float] = []

        for i in range(n):
            logger.info("=== Measurement %d/%d ===", i + 1, n)
            duration = self.measure_once()

            if duration > 0:
                values.append(duration)
                logger.info("Measurement %d: %.3fs", i + 1, duration)
            else:
                logger.warning("Measurement %d failed, skipping", i + 1)

            # Wait between measurements (except after the last one)
            if i < n - 1:
                logger.info("Waiting %ds before next measurement...", gap_seconds)
                time.sleep(gap_seconds)

        if not values:
            logger.error("All measurements failed!")
            return {
                "mean": 0.0,
                "std_dev": 0.0,
                "p95": 45.0,
                "all_values": [],
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "count": 0,
            }

        mean_val = statistics.mean(values)
        std_val = statistics.stdev(values) if len(values) > 1 else 0.0
        p95_val = float(np.percentile(values, 95))

        result = {
            "mean": round(mean_val, 3),
            "std_dev": round(std_val, 3),
            "p95": round(p95_val, 3),
            "all_values": [round(v, 3) for v in values],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "count": len(values),
        }

        # Persist to file
        try:
            os.makedirs(os.path.dirname(COLD_START_FILE), exist_ok=True)
            with open(COLD_START_FILE, "w", encoding="utf-8") as f:
                json.dump(result, f, indent=2)
            logger.info("Cold start results saved to %s", COLD_START_FILE)
        except OSError as exc:
            logger.error("Failed to save cold start results: %s", exc)

        logger.info(
            "Cold start summary: mean=%.3fs std=%.3fs p95=%.3fs (n=%d)",
            mean_val,
            std_val,
            p95_val,
            len(values),
        )

        return result

    def load_p95(self) -> float:
        """
        Load the p95 cold start time from the measurements file.
        Returns 45.0 as a safe default if the file doesn't exist.
        """
        try:
            with open(COLD_START_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            p95 = data.get("p95", 45.0)
            logger.debug("Loaded cold start p95 = %.3fs", p95)
            return float(p95)
        except (FileNotFoundError, json.JSONDecodeError, KeyError) as exc:
            logger.warning(
                "Could not load cold start p95 (%s), using default 45.0s", exc
            )
            return 45.0

    def compute_lookahead(self) -> float:
        """
        Compute the lookahead window for predictions.
        Returns: cold_start_p95 + 30 seconds buffer.
        """
        p95 = self.load_p95()
        lookahead = p95 + 30.0
        logger.debug("Lookahead = %.1fs (p95=%.1fs + 30s buffer)", lookahead, p95)
        return lookahead


# ---------------------------------------------------------------------------
# CLI entry point for standalone measurement
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    import argparse

    parser = argparse.ArgumentParser(description="ColdScale cold start measurement")
    parser.add_argument("-n", type=int, default=20, help="Number of measurements")
    parser.add_argument("--gap", type=int, default=30, help="Seconds between measurements")
    args = parser.parse_args()

    measurer = ColdStartMeasurer()
    results = measurer.run_measurements(n=args.n, gap_seconds=args.gap)
    print(json.dumps(results, indent=2))
