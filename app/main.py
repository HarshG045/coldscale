"""
ColdScale — FastAPI Workload Application
The target application being autoscaled by ColdScale.
"""

import asyncio
import logging
import os
import time

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator
from prometheus_client import Gauge

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
PROCESSING_DELAY_MS = int(os.getenv("PROCESSING_DELAY_MS", "120"))
APP_PORT = int(os.getenv("APP_PORT", "8000"))

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("coldscale.app")

# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------
app = FastAPI(
    title="ColdScale Workload",
    description="Simulated workload for the ColdScale autoscaler.",
    version="1.0.0",
)

# ---------------------------------------------------------------------------
# Custom Prometheus metrics
# ---------------------------------------------------------------------------
# ACTIVE_CONNECTIONS = Gauge(
#     "active_connections",
#     "Number of currently active HTTP connections being processed",
# )

# ---------------------------------------------------------------------------
# Prometheus instrumentation (auto-adds /metrics endpoint)
# ---------------------------------------------------------------------------
Instrumentator(
    should_group_status_codes=False,
    should_ignore_untemplated=True,
    should_instrument_requests_inprogress=True,
    excluded_handlers=["/health", "/metrics"],
    inprogress_name="http_requests_inprogress",
    inprogress_labels=True,
).instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)


# ---------------------------------------------------------------------------
# Middleware — track active connections
# ---------------------------------------------------------------------------
@app.middleware("http")
async def track_active_connections(request: Request, call_next):
    """Increment gauge on request start, decrement on completion."""
    # ACTIVE_CONNECTIONS.inc()
    try:
        response = await call_next(request)
        return response
    finally:
        # ACTIVE_CONNECTIONS.dec()
        pass


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.get("/process", tags=["workload"])
async def process():
    """
    Main workload endpoint.
    Simulates processing by sleeping for PROCESSING_DELAY_MS milliseconds.
    """
    start = time.perf_counter()
    await asyncio.sleep(PROCESSING_DELAY_MS / 1000.0)
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    return JSONResponse(
        content={
            "status": "processed",
            "processing_time_ms": round(elapsed_ms, 2),
            "configured_delay_ms": PROCESSING_DELAY_MS,
        }
    )


@app.get("/health", tags=["probes"])
async def health():
    """
    Readiness and liveness probe endpoint.
    Returns a simple status OK response.
    """
    return JSONResponse(content={"status": "ok"})


# ---------------------------------------------------------------------------
# Startup / shutdown events
# ---------------------------------------------------------------------------
@app.on_event("startup")
async def on_startup():
    logger.info(
        "ColdScale workload starting — delay=%dms port=%d",
        PROCESSING_DELAY_MS,
        APP_PORT,
    )


@app.on_event("shutdown")
async def on_shutdown():
    logger.info("ColdScale workload shutting down")


# ---------------------------------------------------------------------------
# Direct execution
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=APP_PORT, log_level="info")
