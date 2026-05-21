"""
ColdScale — Configuration Module
All constants and environment variables in one place.
Other modules import from here.
"""

import os

# ---------------------------------------------------------------------------
# Prometheus
# ---------------------------------------------------------------------------
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")

# ---------------------------------------------------------------------------
# Kubernetes target
# ---------------------------------------------------------------------------
K8S_NAMESPACE = os.getenv("K8S_NAMESPACE", "default")
K8S_DEPLOYMENT = os.getenv("K8S_DEPLOYMENT", "coldscale-app")

# ---------------------------------------------------------------------------
# Scaling bounds
# ---------------------------------------------------------------------------
MIN_PODS = int(os.getenv("MIN_PODS", "1"))
MAX_PODS = int(os.getenv("MAX_PODS", "10"))

# ---------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------
SCALE_COOLDOWN_SEC = int(os.getenv("SCALE_COOLDOWN_SEC", "60"))
ENGINE_INTERVAL_SEC = int(os.getenv("ENGINE_INTERVAL_SEC", "30"))

# ---------------------------------------------------------------------------
# SLA & cost
# ---------------------------------------------------------------------------
SLA_THRESHOLD_MS = float(os.getenv("SLA_THRESHOLD_MS", "500"))
COST_PER_POD_HOUR = float(os.getenv("COST_PER_POD_HOUR", "0.048"))
CAPACITY_PER_POD_RPS = float(os.getenv("CAPACITY_PER_POD_RPS", "10.0"))
SLA_VIOLATION_COST = float(os.getenv("SLA_VIOLATION_COST", "0.001"))

# ---------------------------------------------------------------------------
# Scaling mode & behaviour
# ---------------------------------------------------------------------------
# Modes: 'aggressive' (quick scale-up, slow scale-down)
#         'safe'       (conservative scale-up, quick scale-down)
#         'balanced'   (default — moderate both ways)
SCALING_MODE = os.getenv("SCALING_MODE", "balanced")
ANTI_OSCILLATION_WINDOW_SEC = int(os.getenv("ANTI_OSCILLATION_WINDOW_SEC", "180"))

# ---------------------------------------------------------------------------
# File paths (relative to project root)
# ---------------------------------------------------------------------------
COLD_START_FILE = os.getenv("COLD_START_FILE", "scaler/cold_start_measurements.json")
DECISIONS_LOG = os.getenv("DECISIONS_LOG", "scaler/scaling_decisions.json")
PREDICTIONS_LOG = os.getenv("PREDICTIONS_LOG", "scaler/predictions_log.csv")
SLA_VIOLATION_LOG = os.getenv("SLA_VIOLATION_LOG", "scaler/sla_violations.json")
SCALING_EVENTS_LOG = os.getenv("SCALING_EVENTS_LOG", "scaler/scaling_events.json")
