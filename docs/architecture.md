# ColdScale — Architecture

## System Architecture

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

## Data Flow

1. **Load Test → App**: Locust generates traffic against the demo application
2. **App → Prometheus**: FastAPI auto-instruments metrics (RPS, latency histograms)
3. **Prometheus → Engine**: Scaling engine queries Prometheus for current/historical metrics
4. **Engine → Prophet**: Prophet trains on RPS timeseries, predicts future traffic
5. **Engine → K8s**: Scaling decisions are executed via Kubernetes API
6. **Engine → Dashboard**: Decisions logged to JSON, pushed via WebSocket
7. **Dashboard → User**: Real-time visualization of all metrics and decisions

## Key Design Decisions

### Why Prophet over LSTM?
Prophet is **interpretable** — you can inspect trend, seasonality, and changepoint components.
For an autoscaler, understanding *why* a prediction was made is as important as the prediction itself.

### Why cold-start-aware lookahead?
The prediction horizon is set to `cold_start_p95 + 30s buffer`. This ensures pods are pre-scaled
*before* traffic arrives, accounting for the time new pods need to become ready.

### Why anti-oscillation?
Without oscillation detection, rapid traffic fluctuations can cause flip-flop scaling
(scale up → scale down → scale up in quick succession), wasting resources and destabilizing the cluster.

### Scaling Modes
- **Aggressive**: Lower surge threshold (10%), shorter cooldown, faster response
- **Safe**: Higher surge threshold (30%), longer cooldown, conservative scaling
- **Balanced**: Default moderate settings (20% threshold, standard cooldown)
