"""
ColdScale — Prometheus Metrics Client
Wrapper around Prometheus HTTP API for fetching workload metrics.
All methods return safe defaults on error and never raise exceptions.
"""

import logging
from datetime import datetime, timezone
from typing import List, Dict, Optional

import requests

logger = logging.getLogger("coldscale.prometheus_client")


class MetricsClient:
    """Fetches live metrics from Prometheus for the ColdScale autoscaler."""

    def __init__(self, prometheus_url: str = "http://localhost:9090"):
        self.base_url = prometheus_url.rstrip("/")
        self.query_url = f"{self.base_url}/api/v1/query"
        self.query_range_url = f"{self.base_url}/api/v1/query_range"
        self.timeout = 10  # seconds

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _instant_query(self, promql: str) -> Optional[float]:
        """Execute an instant PromQL query and return the scalar value."""
        try:
            resp = requests.get(
                self.query_url,
                params={"query": promql},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()

            if data.get("status") != "success":
                logger.warning("Prometheus query failed: %s", data)
                return None

            results = data.get("data", {}).get("result", [])
            if not results:
                logger.debug("Empty result for query: %s", promql)
                return None

            # Return the value from the first result vector element
            value_pair = results[0].get("value", [None, None])
            raw = value_pair[1]
            if raw is None or raw == "NaN":
                return None
            return float(raw)

        except requests.exceptions.RequestException as exc:
            logger.error("Prometheus request error: %s", exc)
            return None
        except (ValueError, KeyError, IndexError) as exc:
            logger.error("Prometheus response parse error: %s", exc)
            return None

    def _range_query(self, promql: str, start: float, end: float, step: str) -> List[Dict]:
        """Execute a range query and return list of {timestamp, value}."""
        try:
            resp = requests.get(
                self.query_range_url,
                params={
                    "query": promql,
                    "start": start,
                    "end": end,
                    "step": step,
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()

            if data.get("status") != "success":
                logger.warning("Prometheus range query failed: %s", data)
                return []

            results = data.get("data", {}).get("result", [])
            if not results:
                return []

            points = []
            for ts, val in results[0].get("values", []):
                if val == "NaN":
                    continue
                points.append({
                    "timestamp": datetime.fromtimestamp(ts, tz=timezone.utc),
                    "value": float(val),
                })
            return points

        except requests.exceptions.RequestException as exc:
            logger.error("Prometheus range request error: %s", exc)
            return []
        except (ValueError, KeyError, IndexError) as exc:
            logger.error("Prometheus range parse error: %s", exc)
            return []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def get_current_rps(self) -> float:
        """
        Current requests per second across all pods.
        Query: sum(rate(http_requests_total[1m]))
        """
        promql = 'sum(rate(http_requests_total[1m]))'
        result = self._instant_query(promql)
        if result is None:
            logger.debug("get_current_rps returning default 0.0")
            return 0.0
        return round(result, 2)

    def get_current_pod_count(self) -> int:
        """
        Number of running pods for the targeted deployment.
        Query: count(up{job="<K8S_DEPLOYMENT>"})
        """
        from scaler.config import K8S_DEPLOYMENT
        promql = f'count(up{{job="{K8S_DEPLOYMENT}"}})'
        result = self._instant_query(promql)
        if result is None:
            logger.debug("get_current_pod_count returning default 0")
            return 0
        return int(result)

    def get_p95_latency_ms(self) -> float:
        """
        P95 request latency in milliseconds.
        Query: histogram_quantile(0.95, sum(rate(
               http_request_duration_seconds_bucket[1m])) by (le)) * 1000
        """
        promql = (
            'histogram_quantile(0.95, '
            'sum(rate(http_request_duration_seconds_bucket[1m])) by (le)'
            ') * 1000'
        )
        result = self._instant_query(promql)
        if result is None:
            logger.debug("get_p95_latency_ms returning default 0.0")
            return 0.0
        return round(result, 2)

    def get_timeseries(self, minutes: int = 60) -> List[Dict]:
        """
        Historical RPS timeseries for Prophet training.
        Returns list of {"timestamp": datetime, "value": float}.
        Step size: 15 seconds.
        """
        import time as _time

        end = _time.time()
        start = end - (minutes * 60)
        promql = 'sum(rate(http_requests_total[1m]))'

        return self._range_query(promql, start, end, "15s")

    def get_sla_violation_rate(self) -> float:
        """
        Estimated SLA violations per minute.
        Counts requests exceeding the SLA threshold bucket.
        """
        promql = (
            'sum(rate(http_request_duration_seconds_count[1m])) - '
            'sum(rate(http_request_duration_seconds_bucket{le="0.5"}[1m]))'
        )
        result = self._instant_query(promql)
        if result is None:
            return 0.0
        # Violations per second → per minute
        return round(max(result * 60, 0.0), 2)
