"""
ColdScale — SLA Tracker Module
Tracks SLA violations, availability, and downtime metrics.
Provides timeline data for dashboard visualization.
"""

import json
import logging
import os
import time
from collections import deque
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Dict, List, Optional

from scaler.config import SLA_THRESHOLD_MS

logger = logging.getLogger("coldscale.sla_tracker")

# Default log path
SLA_LOG_PATH = os.getenv("SLA_VIOLATION_LOG", "scaler/sla_violations.json")


@dataclass
class SLAViolation:
    """Single SLA violation event."""
    timestamp: str
    violation_type: str   # 'latency', 'failure', 'timeout'
    p95_latency_ms: float
    threshold_ms: float
    severity: str         # 'warning', 'critical'
    pod_count: int = 0
    rps: float = 0.0


class SLATracker:
    """
    Tracks SLA violations with rolling windows for
    availability calculation and timeline export.
    """

    def __init__(self, threshold_ms: float = None, window_size: int = 1000):
        self.threshold_ms = threshold_ms or SLA_THRESHOLD_MS
        self.window_size = window_size

        # Rolling window of check results (True = pass, False = violation)
        self._checks: deque = deque(maxlen=window_size)
        # Rolling window of violations for timeline
        self._violations: deque = deque(maxlen=500)
        # Counters
        self.total_violations = 0
        self.total_checks = 0
        self.total_timeouts = 0
        self.total_failures = 0
        # Downtime tracking
        self._violation_start: Optional[float] = None
        self.cumulative_downtime_sec = 0.0

    # ------------------------------------------------------------------
    # Core tracking
    # ------------------------------------------------------------------
    def record_check(
        self,
        p95_latency_ms: float,
        failure_rate: float = 0.0,
        pod_count: int = 0,
        rps: float = 0.0,
    ) -> Optional[SLAViolation]:
        """
        Record one SLA check cycle. Returns a SLAViolation if threshold breached.

        Args:
            p95_latency_ms: Current P95 latency in milliseconds
            failure_rate: Fraction of failed requests (0-1)
            pod_count: Current pod count
            rps: Current requests per second
        """
        self.total_checks += 1
        violation = None

        # Check P95 latency
        is_latency_violation = p95_latency_ms > self.threshold_ms

        # Check failure rate (> 5% = violation)
        is_failure_violation = failure_rate > 0.05

        # Check for timeout (P95 > 5000ms)
        is_timeout = p95_latency_ms > 5000

        if is_latency_violation or is_failure_violation:
            self.total_violations += 1
            if is_timeout:
                self.total_timeouts += 1
            if is_failure_violation:
                self.total_failures += 1

            # Determine severity
            if p95_latency_ms > self.threshold_ms * 2 or failure_rate > 0.10:
                severity = "critical"
            else:
                severity = "warning"

            # Determine violation type
            if is_failure_violation:
                vtype = "failure"
            elif is_timeout:
                vtype = "timeout"
            else:
                vtype = "latency"

            violation = SLAViolation(
                timestamp=datetime.now(timezone.utc).isoformat(),
                violation_type=vtype,
                p95_latency_ms=round(p95_latency_ms, 2),
                threshold_ms=self.threshold_ms,
                severity=severity,
                pod_count=pod_count,
                rps=round(rps, 2),
            )
            self._violations.append(violation)
            self._checks.append(False)

            # Track downtime duration
            if self._violation_start is None:
                self._violation_start = time.monotonic()

            logger.warning(
                "SLA VIOLATION [%s]: P95=%.0fms threshold=%.0fms severity=%s",
                vtype, p95_latency_ms, self.threshold_ms, severity,
            )
        else:
            self._checks.append(True)
            # End downtime period
            if self._violation_start is not None:
                duration = time.monotonic() - self._violation_start
                self.cumulative_downtime_sec += duration
                self._violation_start = None

        return violation

    # ------------------------------------------------------------------
    # Metrics
    # ------------------------------------------------------------------
    def get_availability_pct(self) -> float:
        """Rolling availability percentage from recent checks."""
        if not self._checks:
            return 100.0
        passed = sum(1 for c in self._checks if c)
        return round(passed / len(self._checks) * 100, 2)

    def get_downtime_sec(self) -> float:
        """Total cumulative downtime in seconds."""
        extra = 0.0
        if self._violation_start is not None:
            extra = time.monotonic() - self._violation_start
        return round(self.cumulative_downtime_sec + extra, 1)

    def get_summary(self) -> Dict:
        """Return complete SLA summary for dashboard."""
        return {
            "total_violations": self.total_violations,
            "total_checks": self.total_checks,
            "total_timeouts": self.total_timeouts,
            "total_failures": self.total_failures,
            "availability_pct": self.get_availability_pct(),
            "downtime_sec": self.get_downtime_sec(),
            "threshold_ms": self.threshold_ms,
            "violation_rate": round(
                self.total_violations / max(self.total_checks, 1) * 100, 2
            ),
        }

    def get_timeline(self, limit: int = 100) -> List[Dict]:
        """Return recent violations as serializable dicts."""
        recent = list(self._violations)[-limit:]
        return [asdict(v) for v in recent]

    def get_heatmap_data(self, limit: int = 60) -> List[Dict]:
        """
        Return P95 latency values for heatmap visualization.
        Each entry: {timestamp, value, severity}
        """
        recent = list(self._violations)[-limit:]
        return [
            {
                "timestamp": v.timestamp,
                "value": v.p95_latency_ms,
                "severity": v.severity,
            }
            for v in recent
        ]

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def save_violations(self, path: str = None) -> None:
        """Persist violations to JSON file."""
        path = path or SLA_LOG_PATH
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            data = {
                "summary": self.get_summary(),
                "violations": self.get_timeline(500),
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            logger.debug("SLA violations saved to %s", path)
        except OSError as exc:
            logger.error("Failed to save SLA violations: %s", exc)

    def load_violations(self, path: str = None) -> None:
        """Load violations from JSON file to restore state."""
        path = path or SLA_LOG_PATH
        try:
            if not os.path.exists(path):
                return
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            summary = data.get("summary", {})
            self.total_violations = summary.get("total_violations", 0)
            self.total_checks = summary.get("total_checks", 0)
            self.total_timeouts = summary.get("total_timeouts", 0)
            self.total_failures = summary.get("total_failures", 0)
            logger.info("Loaded SLA state: %d violations from %s", self.total_violations, path)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to load SLA violations: %s", exc)
