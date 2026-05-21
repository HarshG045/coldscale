# ColdScale — API Reference

## Dashboard API (`localhost:5000`)

### Metrics

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/metrics` | Current live metrics (RPS, pods, P95, cost, SLA, MAPE) |
| `GET` | `/api/decisions` | Last 50 scaling decisions |
| `GET` | `/api/pods` | Current pod list with status |
| `GET` | `/api/comparison` | HPA vs ColdScale comparison data |
| `GET` | `/api/coldstart` | Cold start measurement data |

### Control Actions (`POST /api/control`)

All control actions are sent as JSON to `POST /api/control` with `{"action": "<action_name>"}`.

| Action | Parameters | Description |
|--------|-----------|-------------|
| `start_engine` | — | Start the ColdScale scaling engine |
| `stop_engine` | — | Stop the scaling engine |
| `start_hpa` | — | Enable Kubernetes HPA |
| `stop_hpa` | — | Disable HPA |
| `start_locust` | `scenario`, `users`, `spawn_rate`, `host`, `duration` | Start a load test |
| `stop_locust` | — | Stop running load test |
| `trigger_spike` | `host` | Quick 2-minute spike test (100 users) |
| `run_coldstart` | `iterations` | Run cold start measurement |
| `save_config` | `config: {}` | Update runtime configuration |
| `test_connection` | `prometheus_url` | Test Prometheus connectivity |
| `clear_decisions` | — | Clear scaling decisions log |
| `clear_predictions` | — | Clear predictions log |
| `kill_all` | — | Kill all background processes |

### WebSocket Events

| Event | Direction | Description |
|-------|-----------|-------------|
| `metrics_update` | Server → Client | Live metrics push every 5 seconds |
| `coldstart_result` | Server → Client | Cold start measurement result |

## Demo App API (`localhost:8001`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/data` | Mock data endpoint (configurable delay) |
| `GET` | `/api/heavy` | CPU-intensive computation endpoint |
| `GET` | `/api/ml-inference` | Simulated ML inference (variable latency) |
| `POST` | `/api/spike` | Trigger CPU/memory spike |
| `GET` | `/api/process` | Original workload endpoint (backward compat) |
| `POST` | `/api/background-task` | Start background async task |
| `GET` | `/api/status` | App status and config |
| `GET` | `/health` | Liveness probe |
| `GET` | `/ready` | Readiness probe |
| `GET` | `/metrics` | Prometheus metrics |
