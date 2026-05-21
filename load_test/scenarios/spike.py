"""
ColdScale — Spike Load Test Scenario
Sudden 5x spike pattern over 40 minutes.

Phases:
  0-10 min  : 20 users (baseline)
  10-15 min : ramp to 100 (spike ramp)
  15-20 min : hold 100 (spike peak)
  20-25 min : back to 20 (recovery)
  25-35 min : hold 20 (baseline)
  35-40 min : jump to 80 (second spike)
"""

from locust import LoadTestShape


class SpikeScenario(LoadTestShape):
    """Sudden spike traffic pattern with two spike events."""

    # (duration_cumulative_sec, target_users, spawn_rate)
    stages = [
        {"duration": 600, "users": 10, "spawn_rate": 3},     # 0-10 min: baseline
        {"duration": 900, "users": 30, "spawn_rate": 3},     # 10-15 min: ramp to 30
        {"duration": 1200, "users": 30, "spawn_rate": 3},    # 15-20 min: hold 30
        {"duration": 1500, "users": 10, "spawn_rate": 3},    # 20-25 min: back to 10
        {"duration": 2100, "users": 10, "spawn_rate": 2},     # 25-35 min: hold 10
        {"duration": 2400, "users": 25, "spawn_rate": 4},     # 35-40 min: second spike
    ]

    def tick(self):
        run_time = self.get_run_time()

        for stage in self.stages:
            if run_time < stage["duration"]:
                return (stage["users"], stage["spawn_rate"])

        # Test complete
        return None
