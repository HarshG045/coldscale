"""
ColdScale — Cost Model Module
Calculates operational costs and determines if scaling decisions
are economically justified.
"""

import json
import logging
import os

from scaler.config import (
    CAPACITY_PER_POD_RPS,
    COST_PER_POD_HOUR,
    DECISIONS_LOG,
    SLA_THRESHOLD_MS,
)

logger = logging.getLogger("coldscale.cost_model")


class CostModel:
    """Economic analysis for scaling decisions."""

    def hourly_cost(self, pod_count: int) -> float:
        """Calculate hourly cost for a given number of pods."""
        return pod_count * COST_PER_POD_HOUR

    def cost_delta(
        self,
        current_pods: int,
        proposed_pods: int,
        duration_minutes: float = 5.0,
    ) -> float:
        """
        Cost difference between current and proposed pod counts
        over a given duration. Negative means savings.
        """
        delta = (proposed_pods - current_pods) * COST_PER_POD_HOUR * (
            duration_minutes / 60.0
        )
        return round(delta, 6)

    def cost_per_request(self, pod_count: int, rps: float) -> float:
        """Cost per individual request at current scale."""
        if rps <= 0:
            return float("inf")
        hourly = self.hourly_cost(pod_count)
        requests_per_hour = rps * 3600.0
        return round(hourly / requests_per_hour, 8)

    def is_scale_justified(
        self,
        current_pods: int,
        proposed_pods: int,
        predicted_rps: float,
        p95_latency_ms: float,
    ) -> bool:
        """
        Determine whether a scaling action is economically justified.

        Scale UP justified if:
          - P95 latency is approaching SLA threshold (> 80%)
          - OR predicted demand exceeds current capacity

        Scale DOWN justified if:
          - P95 latency is well below SLA threshold (< 50%)
          - AND pod utilization is below 50%
        """
        if proposed_pods > current_pods:
            # Scale-up checks
            approaching_sla = p95_latency_ms > SLA_THRESHOLD_MS * 0.8
            demand_exceeds_capacity = (
                predicted_rps / CAPACITY_PER_POD_RPS > current_pods
            )
            justified = approaching_sla or demand_exceeds_capacity
            logger.debug(
                "Scale-up justification: sla_pressure=%s demand_overflow=%s → %s",
                approaching_sla,
                demand_exceeds_capacity,
                justified,
            )
            return justified

        elif proposed_pods < current_pods:
            # Scale-down checks
            healthy_latency = p95_latency_ms < SLA_THRESHOLD_MS * 0.5
            low_utilization = (
                predicted_rps / CAPACITY_PER_POD_RPS < current_pods * 0.5
            ) if current_pods > 0 else True
            justified = healthy_latency and low_utilization
            logger.debug(
                "Scale-down justification: healthy=%s low_util=%s → %s",
                healthy_latency,
                low_utilization,
                justified,
            )
            return justified

        return False  # No change → no justification needed

    def running_total(self, decisions_log_path: str = None) -> float:
        """
        Calculate cumulative cost from the decisions log.
        Reads all entries and sums cost_delta fields.
        """
        path = decisions_log_path or DECISIONS_LOG
        total = 0.0
        try:
            if not os.path.exists(path):
                return 0.0

            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        total += entry.get("cost_delta", 0.0)
                    except json.JSONDecodeError:
                        continue

            return round(total, 4)

        except OSError as exc:
            logger.error("Failed to read decisions log: %s", exc)
            return 0.0

    def wasted_cost(
        self, pod_count: int, rps: float, duration_minutes: float = 5.0
    ) -> float:
        """
        Calculate cost of idle capacity.
        Idle capacity = pods running but not needed for current RPS.
        """
        needed_pods = max(1, rps / CAPACITY_PER_POD_RPS) if rps > 0 else 1
        idle_pods = max(0, pod_count - needed_pods)
        waste = idle_pods * COST_PER_POD_HOUR * (duration_minutes / 60.0)
        return round(waste, 6)

    def cost_efficiency_score(
        self, pod_count: int, rps: float
    ) -> float:
        """
        Ratio of useful vs total capacity as a percentage.
        100% = every pod is fully utilized.
        """
        if pod_count <= 0:
            return 0.0
        total_capacity = pod_count * CAPACITY_PER_POD_RPS
        if total_capacity <= 0:
            return 0.0
        utilization = min(rps / total_capacity, 1.0)
        return round(utilization * 100, 1)

    def get_cost_timeline(
        self, decisions_log_path: str = None, interval_sec: int = 30
    ) -> list:
        """
        Running cost over time from decisions log.
        Returns list of {timestamp, cumulative_cost, pod_count}.
        """
        path = decisions_log_path or DECISIONS_LOG
        timeline = []
        cumulative = 0.0
        try:
            if not os.path.exists(path):
                return []
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        cumulative += entry.get("cost_delta", 0.0)
                        timeline.append({
                            "timestamp": entry.get("timestamp", ""),
                            "cumulative_cost": round(cumulative, 6),
                            "pod_count": entry.get("target_pods", 0),
                        })
                    except json.JSONDecodeError:
                        continue
            return timeline[-200:]  # Last 200 entries
        except OSError as exc:
            logger.error("Failed to read cost timeline: %s", exc)
            return []

    def compare_hpa_vs_coldscale(
        self, hpa_log_path: str, coldscale_log_path: str
    ) -> dict:
        """
        Compare costs between HPA and ColdScale decision logs.
        Returns dict with cost comparison metrics.
        """
        hpa_cost = self.running_total(hpa_log_path)
        cs_cost = self.running_total(coldscale_log_path)
        savings = hpa_cost - cs_cost
        savings_pct = (savings / max(hpa_cost, 0.0001)) * 100 if hpa_cost > 0 else 0.0

        return {
            "hpa_cost": round(hpa_cost, 4),
            "coldscale_cost": round(cs_cost, 4),
            "savings": round(savings, 4),
            "savings_pct": round(savings_pct, 1),
        }
