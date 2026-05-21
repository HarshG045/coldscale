"""
ColdScale — Flash Crowd Load Test Scenario
Surprise instant spikes simulating viral/flash crowd events.

Phases:
  0-15 min  : 15 users (quiet baseline)
  15-16 min : instant jump to 120 (flash #1)
  16-25 min : hold 120
  25-26 min : back to 15
  26-30 min : hold 15 (recovery)
  30-31 min : second flash to 90 (flash #2)
  31-35 min : hold 90
"""

from locust import LoadTestShape


class FlashScenario(LoadTestShape):
    """Flash crowd traffic pattern with instant spikes."""

    # Each stage: cumulative seconds, target users, spawn rate
    stages = [
        {"duration": 900, "users": 15, "spawn_rate": 5},      # 0-15 min: baseline
        {"duration": 960, "users": 120, "spawn_rate": 120},    # 15-16 min: flash #1
        {"duration": 1500, "users": 120, "spawn_rate": 10},    # 16-25 min: hold
        {"duration": 1560, "users": 15, "spawn_rate": 120},    # 25-26 min: drop
        {"duration": 1800, "users": 15, "spawn_rate": 5},      # 26-30 min: recovery
        {"duration": 1860, "users": 90, "spawn_rate": 90},     # 30-31 min: flash #2
        {"duration": 2100, "users": 90, "spawn_rate": 10},     # 31-35 min: hold
    ]

    def tick(self):
        run_time = self.get_run_time()

        for stage in self.stages:
            if run_time < stage["duration"]:
                return (stage["users"], stage["spawn_rate"])

        return None
