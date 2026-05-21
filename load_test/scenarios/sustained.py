"""
ColdScale — Sustained Heavy Load Scenario
Constant high load for 60 minutes to test steady-state performance.

Phases:
  0-5 min   : 20 users (warm-up)
  5-10 min  : ramp to 80 (ramp-up)
  10-55 min : hold 80 (sustained heavy load)
  55-60 min : ramp down to 10 (cool-down)
"""

from locust import LoadTestShape


class SustainedScenario(LoadTestShape):
    """Sustained heavy load traffic pattern."""

    WARMUP_END = 300        # 5 min
    RAMP_END = 600          # 10 min
    SUSTAINED_END = 3300    # 55 min
    COOLDOWN_END = 3600     # 60 min

    WARMUP_USERS = 20
    PEAK_USERS = 80
    COOLDOWN_USERS = 10
    SPAWN_RATE = 5

    def tick(self):
        run_time = self.get_run_time()

        if run_time > self.COOLDOWN_END:
            return None  # Test complete

        if run_time <= self.WARMUP_END:
            return (self.WARMUP_USERS, self.SPAWN_RATE)

        if run_time <= self.RAMP_END:
            # Linear ramp to peak
            progress = (run_time - self.WARMUP_END) / (self.RAMP_END - self.WARMUP_END)
            target = int(self.WARMUP_USERS + (self.PEAK_USERS - self.WARMUP_USERS) * progress)
            return (target, self.SPAWN_RATE)

        if run_time <= self.SUSTAINED_END:
            return (self.PEAK_USERS, self.SPAWN_RATE)

        # Cool-down ramp
        progress = (run_time - self.SUSTAINED_END) / (self.COOLDOWN_END - self.SUSTAINED_END)
        target = int(self.PEAK_USERS - (self.PEAK_USERS - self.COOLDOWN_USERS) * progress)
        return (target, self.SPAWN_RATE)
