"""
ColdScale — Demo Application Backend
A production-like FastAPI application used for testing the ColdScale autoscaler.
Features:
  - Multiple endpoints with varying workload profiles
  - Prometheus metrics (auto + custom)
  - Configurable latency, CPU, and memory spikes
  - Background async tasks
  - Health and readiness probes
"""

import asyncio
import hashlib
import logging
import math
import os
import random
import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, Request, Response, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import (
    Counter,
    Gauge,
    Histogram,
    Summary,
    generate_latest,
    CONTENT_TYPE_LATEST,
)
from prometheus_fastapi_instrumentator import Instrumentator

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
APP_PORT = int(os.getenv("APP_PORT", "8000"))
PROCESSING_DELAY_MS = int(os.getenv("PROCESSING_DELAY_MS", "120"))
HEAVY_DELAY_MS = int(os.getenv("HEAVY_DELAY_MS", "500"))
ML_DELAY_MS = int(os.getenv("ML_DELAY_MS", "300"))
ENABLE_LATENCY_JITTER = os.getenv("ENABLE_LATENCY_JITTER", "true").lower() == "true"
JITTER_RANGE_MS = int(os.getenv("JITTER_RANGE_MS", "50"))
SPIKE_CPU_DURATION_MS = int(os.getenv("SPIKE_CPU_DURATION_MS", "2000"))
SPIKE_MEMORY_MB = int(os.getenv("SPIKE_MEMORY_MB", "64"))

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("coldscale.demo_app")

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(
    title="ColdScale Demo Application",
    description=(
        "Production-like demo workload for the ColdScale predictive autoscaler. "
        "Exposes multiple endpoints with configurable latency, CPU/memory spike "
        "simulation, and Prometheus metrics."
    ),
    version="2.0.0",
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Custom Prometheus Metrics
# ---------------------------------------------------------------------------
REQUEST_COUNT = Counter(
    "coldscale_requests_total",
    "Total requests by endpoint and method",
    ["endpoint", "method", "status"],
)
ACTIVE_CONNECTIONS = Gauge(
    "coldscale_active_connections",
    "Number of currently active HTTP connections",
)
REQUEST_LATENCY = Histogram(
    "coldscale_request_duration_seconds",
    "Request latency in seconds by endpoint",
    ["endpoint"],
    buckets=[0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0],
)
BACKGROUND_TASKS_RUNNING = Gauge(
    "coldscale_background_tasks_running",
    "Number of background tasks currently executing",
)
CPU_SPIKE_COUNT = Counter(
    "coldscale_cpu_spikes_total",
    "Total number of CPU spike events triggered",
)
MEMORY_SPIKE_COUNT = Counter(
    "coldscale_memory_spikes_total",
    "Total number of memory spike events triggered",
)
ML_INFERENCE_LATENCY = Summary(
    "coldscale_ml_inference_seconds",
    "ML inference latency distribution",
)

# ---------------------------------------------------------------------------
# Auto-instrumentation (standard HTTP metrics + /metrics endpoint)
# ---------------------------------------------------------------------------
Instrumentator(
    should_group_status_codes=False,
    should_ignore_untemplated=True,
    should_instrument_requests_inprogress=True,
    excluded_handlers=["/health", "/ready", "/metrics"],
    inprogress_name="http_requests_inprogress",
    inprogress_labels=True,
).instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)

# ---------------------------------------------------------------------------
# Shared state
# ---------------------------------------------------------------------------
_startup_time: Optional[float] = None
_is_ready = False
_background_memory_blocks: list = []  # for memory spike simulation


# ---------------------------------------------------------------------------
# Middleware — metrics tracking
# ---------------------------------------------------------------------------
@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    """Track active connections and per-endpoint latency."""
    ACTIVE_CONNECTIONS.inc()
    start = time.perf_counter()
    try:
        response = await call_next(request)
        duration = time.perf_counter() - start
        endpoint = request.url.path
        REQUEST_COUNT.labels(
            endpoint=endpoint,
            method=request.method,
            status=response.status_code,
        ).inc()
        REQUEST_LATENCY.labels(endpoint=endpoint).observe(duration)
        return response
    except Exception:
        raise
    finally:
        ACTIVE_CONNECTIONS.dec()


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------
def _jittered_delay(base_ms: int) -> float:
    """Return delay in seconds, optionally with random jitter."""
    if ENABLE_LATENCY_JITTER:
        jitter = random.uniform(-JITTER_RANGE_MS, JITTER_RANGE_MS)
        return max(0.001, (base_ms + jitter) / 1000.0)
    return base_ms / 1000.0


def _cpu_intensive_work(duration_ms: int):
    """Burn CPU for approximately duration_ms milliseconds."""
    end = time.perf_counter() + (duration_ms / 1000.0)
    result = 0
    while time.perf_counter() < end:
        # Compute-heavy operations
        for i in range(1000):
            result += math.sin(i) * math.cos(i)
            hashlib.sha256(str(i).encode()).hexdigest()
    return result


async def _simulate_background_task(task_id: str, duration_sec: float):
    """Simulate a background async task."""
    BACKGROUND_TASKS_RUNNING.inc()
    logger.info("Background task %s started (%.1fs)", task_id, duration_sec)
    try:
        await asyncio.sleep(duration_sec)
        logger.info("Background task %s completed", task_id)
    finally:
        BACKGROUND_TASKS_RUNNING.dec()


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/data", tags=["workload"])
async def api_data():
    """
    Standard data endpoint — simulates a typical API call.
    Returns mock data with configurable processing delay.
    """
    delay = _jittered_delay(PROCESSING_DELAY_MS)
    await asyncio.sleep(delay)

    return JSONResponse(content={
        "status": "ok",
        "data": {
            "items": [
                {"id": i, "name": f"item_{i}", "value": round(random.uniform(1, 100), 2)}
                for i in range(1, 11)
            ],
            "total": 10,
            "page": 1,
        },
        "processing_time_ms": round(delay * 1000, 2),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


@app.get("/api/heavy", tags=["workload"])
async def api_heavy():
    """
    CPU-heavy endpoint — simulates compute-intensive operations.
    Performs real CPU work (hashing, math) for HEAVY_DELAY_MS.
    """
    start = time.perf_counter()

    # Run CPU-intensive work in thread pool to not block event loop
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _cpu_intensive_work, HEAVY_DELAY_MS)

    elapsed_ms = (time.perf_counter() - start) * 1000

    return JSONResponse(content={
        "status": "processed",
        "operation": "heavy_compute",
        "processing_time_ms": round(elapsed_ms, 2),
        "configured_delay_ms": HEAVY_DELAY_MS,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


@app.get("/api/ml-inference", tags=["workload"])
async def api_ml_inference():
    """
    Simulated ML inference endpoint.
    Variable latency simulating model prediction with occasional slow responses.
    """
    with ML_INFERENCE_LATENCY.time():
        # Simulate model loading jitter (10% chance of 2x latency)
        multiplier = 2.0 if random.random() < 0.10 else 1.0
        delay = _jittered_delay(int(ML_DELAY_MS * multiplier))
        await asyncio.sleep(delay)

        # Simulate prediction output
        prediction = {
            "class": random.choice(["cat", "dog", "bird", "fish", "horse"]),
            "confidence": round(random.uniform(0.70, 0.99), 4),
            "latency_ms": round(delay * 1000, 2),
            "model_version": "v1.2.3",
        }

    return JSONResponse(content={
        "status": "ok",
        "prediction": prediction,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


@app.post("/api/spike", tags=["simulation"])
async def api_spike(
    cpu_ms: int = SPIKE_CPU_DURATION_MS,
    memory_mb: int = SPIKE_MEMORY_MB,
    spike_type: str = "cpu",
):
    """
    Trigger artificial CPU or memory spike.
    Used for testing autoscaler responsiveness.

    Args:
        cpu_ms: Duration of CPU spike in milliseconds
        memory_mb: Amount of memory to allocate (MB)
        spike_type: 'cpu', 'memory', or 'both'
    """
    result = {"spike_type": spike_type, "timestamp": datetime.now(timezone.utc).isoformat()}

    if spike_type in ("cpu", "both"):
        CPU_SPIKE_COUNT.inc()
        start = time.perf_counter()
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, _cpu_intensive_work, cpu_ms)
        result["cpu_duration_ms"] = round((time.perf_counter() - start) * 1000, 2)

    if spike_type in ("memory", "both"):
        MEMORY_SPIKE_COUNT.inc()
        # Allocate memory block
        block = bytearray(memory_mb * 1024 * 1024)
        _background_memory_blocks.append(block)
        result["memory_allocated_mb"] = memory_mb

        # Schedule cleanup after 30 seconds
        async def _cleanup():
            await asyncio.sleep(30)
            if block in _background_memory_blocks:
                _background_memory_blocks.remove(block)

        asyncio.create_task(_cleanup())

    return JSONResponse(content={"status": "spike_triggered", **result})


@app.get("/process", tags=["workload"])
@app.get("/api/process", tags=["workload"])
async def api_process():
    """
    Original workload endpoint — backward compatible with existing locust tests.
    Simulates processing with PROCESSING_DELAY_MS delay.
    """
    start = time.perf_counter()
    await asyncio.sleep(PROCESSING_DELAY_MS / 1000.0)
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    return JSONResponse(content={
        "status": "processed",
        "processing_time_ms": round(elapsed_ms, 2),
        "configured_delay_ms": PROCESSING_DELAY_MS,
    })


@app.post("/api/background-task", tags=["simulation"])
async def start_background_task(
    background_tasks: BackgroundTasks,
    duration_sec: float = 10.0,
):
    """
    Start a background async task.
    Useful for testing concurrent load and resource usage.
    """
    task_id = f"task_{int(time.time() * 1000) % 100000}"
    asyncio.create_task(_simulate_background_task(task_id, duration_sec))

    return JSONResponse(content={
        "status": "task_started",
        "task_id": task_id,
        "duration_sec": duration_sec,
    })


@app.get("/api/status", tags=["info"])
async def api_status():
    """
    Application status with uptime and runtime info.
    """
    uptime = time.time() - _startup_time if _startup_time else 0
    return JSONResponse(content={
        "status": "running",
        "version": "2.0.0",
        "uptime_seconds": round(uptime, 1),
        "ready": _is_ready,
        "config": {
            "processing_delay_ms": PROCESSING_DELAY_MS,
            "heavy_delay_ms": HEAVY_DELAY_MS,
            "ml_delay_ms": ML_DELAY_MS,
            "jitter_enabled": ENABLE_LATENCY_JITTER,
            "jitter_range_ms": JITTER_RANGE_MS,
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


# ---------------------------------------------------------------------------
# Health & Readiness Probes
# ---------------------------------------------------------------------------
@app.get("/health", tags=["probes"])
async def health():
    """Liveness probe — always returns OK if the process is running."""
    return JSONResponse(content={"status": "ok"})


@app.get("/ready", tags=["probes"])
async def readiness():
    """
    Readiness probe — returns OK only after startup is complete.
    Returns 503 during initialization.
    """
    if _is_ready:
        return JSONResponse(content={"status": "ready"})
    return JSONResponse(content={"status": "not_ready"}, status_code=503)


# ---------------------------------------------------------------------------
# Startup / Shutdown
# ---------------------------------------------------------------------------
@app.on_event("startup")
async def on_startup():
    global _startup_time, _is_ready
    _startup_time = time.time()
    logger.info(
        "ColdScale Demo App starting — delay=%dms heavy=%dms ml=%dms port=%d",
        PROCESSING_DELAY_MS,
        HEAVY_DELAY_MS,
        ML_DELAY_MS,
        APP_PORT,
    )
    # Simulate initialization delay (model loading, cache warming)
    await asyncio.sleep(2.0)
    _is_ready = True
    logger.info("ColdScale Demo App ready")


@app.on_event("shutdown")
async def on_shutdown():
    logger.info("ColdScale Demo App shutting down")
    _background_memory_blocks.clear()


# ---------------------------------------------------------------------------
# Serve frontend static files (if directory exists)
# ---------------------------------------------------------------------------
_frontend_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.isdir(_frontend_dir):
    from fastapi.responses import FileResponse

    @app.get("/", tags=["frontend"])
    async def serve_frontend():
        return FileResponse(os.path.join(_frontend_dir, "index.html"))

    app.mount("/css", StaticFiles(directory=os.path.join(_frontend_dir, "css")), name="css")
    app.mount("/js", StaticFiles(directory=os.path.join(_frontend_dir, "js")), name="js")


# ---------------------------------------------------------------------------
# Direct execution
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=APP_PORT, log_level="info")
