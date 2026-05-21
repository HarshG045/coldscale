# ColdScale — Cold-Start Aware Predictive Autoscaler for Kubernetes

> **HPA reacts after a spike. KEDA reacts on threshold crossing. ColdScale reacts _before_ the spike, timed to pod readiness.**

ColdScale measures pod startup time (cold start P95), predicts traffic 90 seconds ahead using Facebook Prophet, and pre-scales Kubernetes deployments BEFORE the spike arrives — eliminating SLA violations caused by pod startup lag.

## Architecture

```
                    ┌─────────────────────────────────────────────────────────┐
                    │                   ColdScale Platform                    │
                    │                                                         │
   ┌──────────┐    │  ┌──────────┐    ┌──────────────┐    ┌──────────────┐  │
   │  Locust   │───▶│  │ Demo App │───▶│  Prometheus   │───▶│   Grafana    │  │
   │ Load Test │    │  │ (FastAPI)│    │  (Metrics)    │    │ (Dashboards) │  │
   └──────────┘    │  └──────────┘    └──────┬───────┘    └──────────────┘  │
                    │                          │                              │
                    │                 ┌────────▼────────┐                    │
                    │                 │  Scaling Engine   │                    │
                    │                 │                   │                    │
                    │                 │ ┌───────────────┐ │                    │
                    │                 │ │   Prophet      │ │  ┌─────────────┐ │
                    │                 │ │   Predictor    │─┼─▶│ Kubernetes   │ │
                    │                 │ └───────────────┘ │  │ API Server   │ │
                    │                 │ ┌───────────────┐ │  └─────────────┘ │
                    │                 │ │ Cold Start     │ │                    │
                    │                 │ │ Measurer       │ │                    │
                    │                 │ └───────────────┘ │                    │
                    │                 │ ┌───────────────┐ │                    │
                    │                 │ │ SLA Tracker    │ │                    │
                    │                 │ └───────────────┘ │                    │
                    │                 │ ┌───────────────┐ │                    │
                    │                 │ │ Cost Model     │ │                    │
                    │                 │ └───────────────┘ │                    │
                    │                 └─────────┬─────────┘                    │
                    │                           │                              │
                    │                  ┌────────▼────────┐                    │
                    │                  │   Dashboard      │                    │
                    │                  │ (Flask+SocketIO) │                    │
                    │                  └─────────────────┘                    │
                    └─────────────────────────────────────────────────────────┘
```

## Quick Start

### Option 1: Docker Compose (Fastest)

```bash
cd coldscale
docker-compose up -d

# Access:
#   Demo App:    http://localhost:8001
#   Workload:    http://localhost:8000
#   Prometheus:  http://localhost:9090
#   Grafana:     http://localhost:3000 (admin/coldscale)
```

### Option 2: Minikube (Full K8s)

See [docs/setup-guide.md](docs/setup-guide.md) for detailed instructions.

```bash
# 1. Setup cluster
bash scripts/setup.sh

# 2. Install dependencies
pip install -r scaler/requirements.txt
pip install -r dashboard/requirements.txt

# 3. Port-forward Prometheus
kubectl port-forward -n monitoring svc/kube-prom-kube-prometheus-prometheus 9090:9090 &

# 4. Measure cold start time (~15 min)
bash scripts/measure_coldstart.sh

# 5. Start dashboard
python dashboard/app.py
```

Open **http://localhost:5000** in your browser.

## Project Structure

```
coldscale/
├── app/                       Original FastAPI workload
├── demo_app/                  ★ Enhanced demo application
│   ├── backend/               FastAPI with 6+ production endpoints
│   ├── frontend/              7-page SPA (Home, Metrics, Load Gen, ...)
│   └── Dockerfile
├── scaler/                    ★ Core autoscaling engine
│   ├── config.py              Configuration with scaling modes
│   ├── scaling_engine.py      Main loop + anti-oscillation
│   ├── predictor.py           Prophet + anomaly detection
│   ├── cold_start.py          P50/P95/P99 startup measurement
│   ├── cost_model.py          Cost analysis + HPA comparison
│   ├── sla_tracker.py         ★ SLA violation tracking
│   └── prometheus_client.py   Metrics fetching
├── dashboard/                 Flask + SocketIO control UI (5 tabs)
├── load_test/                 Locust scenarios (spike, gradual, flash, sustained)
│   └── realtime/              ★ Live stats reporter
├── evaluation/                HPA vs ColdScale comparison
│   └── report_generator.py    ★ Auto report generation (CSV/HTML/PNG)
├── k8s/                       Kubernetes manifests (namespace, ingress, ...)
├── prometheus/                ★ Prometheus config + alerting rules
├── grafana/                   ★ Pre-built dashboards + provisioning
├── configs/                   ★ Master YAML configuration
├── docs/                      ★ Architecture, setup guide, API reference
├── reports/                   ★ Auto-generated experiment reports
├── scripts/                   Setup + experiment automation
├── docker-compose.yaml        ★ Full-stack orchestration
└── logs/
```

Items marked with ★ are new in v2.0.

## Key Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| SLA Threshold | 500ms P95 | Maximum acceptable latency |
| Min Pods | 1 | Minimum deployment replicas |
| Max Pods | 10 | Maximum deployment replicas |
| Cooldown | 60s | Time between scaling decisions |
| Engine Interval | 30s | Decision loop frequency |
| Lookahead | cold_start_p95 + 30s | Prediction horizon |
| Cost Rate | $0.048/pod/hr | AWS t3.small basis |
| Scaling Mode | balanced | aggressive / safe / balanced |
| Anti-Oscillation | 180s | Window for flip-flop detection |

## Scaling Modes

| Mode | Surge Threshold | Cooldown | Stable Cycles | Best For |
|------|----------------|----------|---------------|----------|
| **Aggressive** | 10% | Half | 3 | Flash crowds, low-tolerance SLAs |
| **Balanced** | 20% | Standard | 5 | General workloads |
| **Safe** | 30% | 1.5× | 8 | Cost-sensitive environments |

## Load Test Scenarios

| Scenario | Duration | Pattern | Purpose |
|----------|----------|---------|---------| 
| **Spike** | 40 min | 20→100→20→80 users | Test reactive scaling |
| **Gradual** | 40 min | 10→100 linear ramp | Test predictive accuracy |
| **Flash** | 35 min | 15→120 instant jump | Worst-case surprise test |
| **Sustained** | 60 min | 20→80 constant heavy | Steady-state cost analysis |

## Running Experiments

```bash
# Run HPA baseline
bash scripts/run_experiment.sh --mode hpa --scenario spike

# Run ColdScale test
bash scripts/run_experiment.sh --mode coldscale --scenario spike

# Compare results
python evaluation/compare.py \
  --hpa evaluation/results/hpa_spike_*/ \
  --coldscale evaluation/results/coldscale_spike_*/ \
  --output evaluation/results/comparison.csv

# Generate full report with charts
python evaluation/report_generator.py \
  --hpa evaluation/results/hpa_spike_*/ \
  --coldscale evaluation/results/coldscale_spike_*/
```

## Dashboard

The ColdScale dashboard provides **5 tabs** for real-time monitoring and control:

1. **Overview** — Live RPS, pod count, P95 latency, cost, SLA violations, MAPE
2. **Scaler** — Scaling decisions log, predicted vs actual RPS accuracy
3. **Load Test** — Locust scenario controls with live statistics
4. **Evaluation** — HPA vs ColdScale comparison table and charts
5. **Settings** — Engine configuration, connection tests, cold start measurement

The **Demo App** provides a separate **7-page SPA** with additional views:
Home, Live Metrics, Load Generator, Scaling Dashboard, Analytics, SLA Violations, Cost Analysis.

## Demo App Endpoints

| Endpoint | Description |
|----------|-------------|
| `GET /api/data` | Mock data (configurable latency) |
| `GET /api/heavy` | CPU-intensive compute |
| `GET /api/ml-inference` | Simulated ML inference |
| `POST /api/spike` | Trigger CPU/memory spike |
| `GET /api/process` | Original workload (backward compat) |
| `GET /health` | Liveness probe |
| `GET /ready` | Readiness probe |
| `GET /metrics` | Prometheus metrics |

See [docs/api-reference.md](docs/api-reference.md) for complete API documentation.

## Why Prophet Over LSTM?

Prophet is interpretable — you can inspect trend and seasonality components and explain the prediction. An LSTM is a black box. For a graded project, explainability matters.

## How ColdScale Differs from KEDA

KEDA scales on metric thresholds reactively. It does not model pod startup time or look ahead. ColdScale's lookahead is specifically the cold start duration — that is the gap KEDA does not address.

---

**ColdScale v2.0** — Cold-Start Aware Predictive Autoscaler for Kubernetes
"# coldscale" 
