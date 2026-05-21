"""
ColdScale — Gradual Ramp Load Test Scenario
Linear ramp from 10 to 100 users over 40 minutes.

Phases:
  0-5 min   : 10 users (warm-up)
  5-30 min  : linear ramp 10 → 100
  30-40 min : hold 100 (sustained peak)
"""

from locust import LoadTestShape


class GradualScenario(LoadTestShape):
    """Gradual linear ramp traffic pattern."""

    WARMUP_END = 300       # 5 min
    RAMP_END = 1800        # 30 min
    HOLD_END = 2400        # 40 min

    WARMUP_USERS = 10
    PEAK_USERS = 100
    SPAWN_RATE = 5

    def tick(self):
        run_time = self.get_run_time()

        if run_time > self.HOLD_END:
            return None  # Test complete

        if run_time <= self.WARMUP_END:
            # Warm-up phase
            return (self.WARMUP_USERS, self.SPAWN_RATE)

        if run_time <= self.RAMP_END:
            # Linear ramp phase
            ramp_duration = self.RAMP_END - self.WARMUP_END
            elapsed_in_ramp = run_time - self.WARMUP_END
            progress = elapsed_in_ramp / ramp_duration
            target = int(
                self.WARMUP_USERS
                + (self.PEAK_USERS - self.WARMUP_USERS) * progress
            )
            return (target, self.SPAWN_RATE)

        # Hold phase
        return (self.PEAK_USERS, self.SPAWN_RATE)
