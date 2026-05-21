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
        {"duration": 600, "users": 20, "spawn_rate": 5},     # 0-10 min: baseline
        {"duration": 900, "users": 100, "spawn_rate": 16},    # 10-15 min: ramp to 100
        {"duration": 1200, "users": 100, "spawn_rate": 10},   # 15-20 min: hold 100
        {"duration": 1500, "users": 20, "spawn_rate": 10},    # 20-25 min: back to 20
        {"duration": 2100, "users": 20, "spawn_rate": 5},     # 25-35 min: hold 20
        {"duration": 2400, "users": 80, "spawn_rate": 20},    # 35-40 min: second spike
    ]

    def tick(self):
        run_time = self.get_run_time()

        for stage in self.stages:
            if run_time < stage["duration"]:
                return (stage["users"], stage["spawn_rate"])

        # Test complete
        return None
