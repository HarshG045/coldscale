#!/bin/bash
# ===========================================================================
# ColdScale — Cold Start Measurement Script
# Runs the cold start measurer 20 times and saves results
# ===========================================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

echo "==========================================="
echo "  ColdScale — Cold Start Measurement"
echo "==========================================="
echo ""
echo "  Deployment : coldscale-app"
echo "  Namespace  : default"
echo "  Iterations : 20"
echo "  Gap        : 30 seconds"
echo ""
echo "  This will take approximately 15-20 minutes."
echo "  Press Ctrl+C to cancel."
echo ""
echo "==========================================="

# Ensure the deployment exists
kubectl get deployment coldscale-app -n default > /dev/null 2>&1 || {
    echo "ERROR: Deployment 'coldscale-app' not found in namespace 'default'"
    echo "       Run scripts/setup.sh first."
    exit 1
}

# Run the measurement
echo "[$(date '+%H:%M:%S')] Starting measurements..."
python -m scaler.cold_start -n 20 --gap 30

echo ""
echo "==========================================="
echo "  Measurement complete!"
echo "  Results saved to: scaler/cold_start_measurements.json"
echo "==========================================="

# Display results
if [ -f scaler/cold_start_measurements.json ]; then
    echo ""
    echo "  Results:"
    python -c "
import json
with open('scaler/cold_start_measurements.json') as f:
    d = json.load(f)
print(f'    Mean  : {d[\"mean\"]:.3f}s')
print(f'    Std   : {d[\"std_dev\"]:.3f}s')
print(f'    P95   : {d[\"p95\"]:.3f}s')
print(f'    Count : {d[\"count\"]}')
print(f'    Time  : {d[\"timestamp\"]}')
"
fi
