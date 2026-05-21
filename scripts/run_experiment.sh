#!/bin/bash
# ===========================================================================
# ColdScale — Full Experiment Run Script
# Runs either an HPA baseline or ColdScale test with a spike scenario
#
# Usage:
#   ./run_experiment.sh --mode hpa     --scenario spike
#   ./run_experiment.sh --mode coldscale --scenario spike
# ===========================================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

# ---------------------------------------------------------------------------
# Parse arguments
# ---------------------------------------------------------------------------
MODE="coldscale"
SCENARIO="spike"
DURATION=40    # minutes
USERS=100
SPAWN_RATE=10

while [[ $# -gt 0 ]]; do
    case $1 in
        --mode) MODE="$2"; shift 2 ;;
        --scenario) SCENARIO="$2"; shift 2 ;;
        --duration) DURATION="$2"; shift 2 ;;
        --users) USERS="$2"; shift 2 ;;
        *) echo "Unknown arg: $1"; exit 1 ;;
    esac
done

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
RESULT_DIR="evaluation/results/${MODE}_${SCENARIO}_${TIMESTAMP}"
mkdir -p "$RESULT_DIR"

echo "==========================================="
echo "  ColdScale — Experiment Run"
echo "==========================================="
echo "  Mode     : ${MODE}"
echo "  Scenario : ${SCENARIO}"
echo "  Duration : ${DURATION} min"
echo "  Users    : ${USERS}"
echo "  Output   : ${RESULT_DIR}"
echo "==========================================="

# ---------------------------------------------------------------------------
# Step 1: Configure mode
# ---------------------------------------------------------------------------
echo "[1/5] Configuring ${MODE} mode..."

if [ "$MODE" = "hpa" ]; then
    # Enable HPA, ensure no ColdScale engine is running
    pkill -f "scaling_engine" 2>/dev/null || true
    kubectl apply -f k8s/hpa-baseline.yaml
    echo "       HPA enabled, ColdScale engine stopped"
elif [ "$MODE" = "coldscale" ]; then
    # Disable HPA, start ColdScale engine
    kubectl delete hpa coldscale-hpa 2>/dev/null || true
    echo "       HPA disabled"
    # Start engine in background
    python -m scaler.scaling_engine &
    ENGINE_PID=$!
    echo "       ColdScale engine started (PID: ${ENGINE_PID})"
else
    echo "ERROR: Unknown mode '${MODE}'. Use 'hpa' or 'coldscale'."
    exit 1
fi

# ---------------------------------------------------------------------------
# Step 2: Reset metrics baseline
# ---------------------------------------------------------------------------
echo "[2/5] Waiting 30s for metrics baseline..."
sleep 30

# ---------------------------------------------------------------------------
# Step 3: Start load test
# ---------------------------------------------------------------------------
echo "[3/5] Starting ${SCENARIO} load test..."

LOCUST_HOST=$(minikube service coldscale-app --url 2>/dev/null || echo "http://localhost:8000")

locust -f load_test/locustfile.py \
    -f "load_test/scenarios/${SCENARIO}.py" \
    --host="${LOCUST_HOST}" \
    --headless \
    --users="${USERS}" \
    --spawn-rate="${SPAWN_RATE}" \
    --run-time="${DURATION}m" \
    --csv="${RESULT_DIR}/locust_stats" \
    --only-summary &
LOCUST_PID=$!
echo "       Locust started (PID: ${LOCUST_PID})"

# ---------------------------------------------------------------------------
# Step 4: Wait for experiment to complete
# ---------------------------------------------------------------------------
echo "[4/5] Experiment running... (${DURATION} minutes)"
echo "       Press Ctrl+C to stop early."

wait $LOCUST_PID 2>/dev/null || true
echo "       Load test complete"

# ---------------------------------------------------------------------------
# Step 5: Collect results
# ---------------------------------------------------------------------------
echo "[5/5] Collecting metrics..."

# Stop engine if ColdScale mode
if [ "$MODE" = "coldscale" ] && [ -n "$ENGINE_PID" ]; then
    kill $ENGINE_PID 2>/dev/null || true
    echo "       Engine stopped"
fi

# Copy decisions log
if [ -f scaler/scaling_decisions.json ]; then
    cp scaler/scaling_decisions.json "${RESULT_DIR}/decisions.json"
fi

# Collect Prometheus snapshot
python evaluation/collect_metrics.py \
    --duration "$DURATION" \
    --output "$RESULT_DIR"

echo ""
echo "==========================================="
echo "  Experiment complete!"
echo "  Results saved to: ${RESULT_DIR}/"
echo ""
echo "  Files:"
ls -la "$RESULT_DIR/"
echo ""
echo "  To compare runs:"
echo "    python evaluation/compare.py \\"
echo "      --hpa results/hpa_xxx/ \\"
echo "      --coldscale results/coldscale_xxx/ \\"
echo "      --output results/comparison.csv"
echo "==========================================="
