"""
ColdScale — Real-Time Locust Stats Reporter
Pushes Locust statistics to the ColdScale dashboard via API callbacks.
Run alongside Locust to enable live test metrics in the dashboard.
"""

import json
import logging
import os
import time
import threading

import requests

logger = logging.getLogger("coldscale.stats_reporter")

DASHBOARD_URL = os.getenv("DASHBOARD_URL", "http://localhost:5000")
REPORT_INTERVAL = int(os.getenv("REPORT_INTERVAL", "5"))


class StatsReporter:
    """Periodically fetches Locust stats and pushes to dashboard."""

    def __init__(self, locust_host: str = "http://localhost:8089", dashboard_url: str = None):
        self.locust_host = locust_host.rstrip("/")
        self.dashboard_url = (dashboard_url or DASHBOARD_URL).rstrip("/")
        self._running = False
        self._thread = None

    def start(self):
        """Start the background reporting thread."""
        self._running = True
        self._thread = threading.Thread(target=self._report_loop, daemon=True)
        self._thread.start()
        logger.info("Stats reporter started (locust=%s, dashboard=%s)", self.locust_host, self.dashboard_url)

    def stop(self):
        """Stop the background reporting thread."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
        logger.info("Stats reporter stopped")

    def _report_loop(self):
        """Main reporting loop."""
        while self._running:
            try:
                stats = self._fetch_locust_stats()
                if stats:
                    self._push_to_dashboard(stats)
            except Exception as exc:
                logger.debug("Report cycle error: %s", exc)
            time.sleep(REPORT_INTERVAL)

    def _fetch_locust_stats(self) -> dict:
        """Fetch current stats from Locust's REST API."""
        try:
            resp = requests.get(f"{self.locust_host}/stats/requests", timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                # Extract aggregated stats
                total = data.get("stats", [{}])[-1] if data.get("stats") else {}
                return {
                    "users": data.get("user_count", 0),
                    "rps": round(total.get("current_rps", 0), 2),
                    "fail_ratio": round(total.get("current_fail_per_sec", 0) / max(total.get("current_rps", 0.01), 0.01), 4),
                    "avg_response_time": round(total.get("avg_response_time", 0), 1),
                    "median_response_time": total.get("median_response_time", 0),
                    "p95_response_time": total.get("response_times", {}).get("0.95", 0),
                    "p99_response_time": total.get("response_times", {}).get("0.99", 0),
                    "total_requests": total.get("num_requests", 0),
                    "total_failures": total.get("num_failures", 0),
                }
        except requests.exceptions.RequestException:
            pass
        return None

    def _push_to_dashboard(self, stats: dict):
        """Push stats to dashboard API."""
        try:
            requests.post(
                f"{self.dashboard_url}/api/locust-stats",
                json=stats,
                timeout=3,
            )
        except requests.exceptions.RequestException:
            pass


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    import argparse
    parser = argparse.ArgumentParser(description="ColdScale Locust stats reporter")
    parser.add_argument("--locust", default="http://localhost:8089", help="Locust web UI URL")
    parser.add_argument("--dashboard", default="http://localhost:5000", help="Dashboard API URL")
    args = parser.parse_args()

    reporter = StatsReporter(locust_host=args.locust, dashboard_url=args.dashboard)
    reporter.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        reporter.stop()
