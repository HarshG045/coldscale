"""
ColdScale — Locust Load Test (Main Entry Point)
Tasks: 80% /process, 20% /health
"""

import os

from locust import HttpUser, between, task


class ColdScaleUser(HttpUser):
    """Simulated user hitting the ColdScale FastAPI workload."""

    host = os.getenv("LOCUST_HOST", "http://localhost:8000")
    wait_time = between(0.1, 0.5)

    @task(80)
    def process_request(self):
        """Main workload endpoint — 80% of traffic."""
        with self.client.get("/process", catch_response=True) as resp:
            if resp.status_code == 200:
                resp.success()
            else:
                resp.failure(f"Status {resp.status_code}")

    @task(20)
    def health_check(self):
        """Health probe endpoint — 20% of traffic."""
        with self.client.get("/health", catch_response=True) as resp:
            if resp.status_code == 200:
                resp.success()
            else:
                resp.failure(f"Status {resp.status_code}")
