"""FastAPI application entry point.

Handles startup/shutdown lifecycle via lifespan, CORS, security headers,
rate limiting, global error handling, and route registration.
"""

import asyncio
import json
import logging
import shutil
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.config import settings
from app.core.errors import MirrorXError
from app.core.logging import setup_logging
from app.database import init_db
from app.scheduler import stop_scheduler
from app.schemas import (
    ApiDiscoveryResponse,
    ApiLinks,
    HealthResponse,
    ReadinessResponse,
)

# ── Logging setup (structured JSON) ────────────────────────────

setup_logging(settings.LOG_LEVEL)
logger = logging.getLogger(__name__)

# ── Rate Limiting (in-memory sliding window) ──────────────────

_rate_limit_store: dict[str, list[float]] = defaultdict(list)
_rate_limit_lock = Lock()


def _check_rate_limit(client_id: str) -> bool:
    """Check if client is within rate limit. Returns True if allowed."""
    now = time.time()
    window_start = now - 60  # 1 minute window

    with _rate_limit_lock:
        # Remove expired entries
        _rate_limit_store[client_id] = [
            t for t in _rate_limit_store[client_id] if t > window_start
        ]
        # Check limit
        if len(_rate_limit_store[client_id]) >= settings.RATE_LIMIT_REQUESTS_PER_MINUTE:
            return False
        # Record this request
        _rate_limit_store[client_id].append(now)
        return True


# ── Event Loop Watchdog ───────────────────────────────────────

async def _watch_event_loop(interval: float = 1.0, lag_threshold: float = 2.0) -> None:
    """Background watchdog that measures event loop scheduling lag.

    Every `interval` seconds the task sleeps and measures how much longer the
    sleep actually took. If the loop could not schedule the task back for
    more than `lag_threshold` seconds, something blocked the loop (e.g. a
    sync DB call, a blocking subprocess call or CPU-bound work) and a warning
    with the observed lag is logged.

    Deliberately lightweight: it never inspects stacks, it only measures
    scheduling delay, so it is safe to keep running in production. It exists
    to make regressions like "SSE held a threading.Lock across yield" (which
    used to stall the loop and get the container killed by the liveness
    probe) visible in the logs as they happen.
    """
    loop = asyncio.get_running_loop()
    logger.info(
        "Event loop watchdog started (interval=%.1fs, lag_threshold=%.1fs)",
        interval, lag_threshold,
    )
    try:
        while True:
            expected = interval
            start = loop.time()
            await asyncio.sleep(expected)
            lag = loop.time() - start - expected
            if lag > lag_threshold:
                logger.warning(
                    "Event loop lag detected: %.2fs (threshold %.1fs) - "
                    "a blocking call is likely stalling the loop",
                    lag, lag_threshold,
                )
    except asyncio.CancelledError:
        logger.info("Event loop watchdog stopped")
        raise


# ── Lifespan ──────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: initialize database, clean stale runs, start scheduler. Shutdown: stop gracefully."""
    logger.info("Initializing database...")
    init_db()

    # Clean up stale "running" status from previous session
    logger.info("Cleaning stale running tasks...")
    from app.database import SessionLocal
    from app.models import SyncLog, SyncTask
    db = SessionLocal()
    try:
        # Mark all running tasks as failed
        stale_tasks = db.query(SyncTask).filter(SyncTask.last_status == "running").all()
        for task in stale_tasks:
            task.last_status = "failed"
            logger.info("Marked stale task %d as failed", task.id)
        db.commit()

        # Mark all running logs as failed
        stale_logs = db.query(SyncLog).filter(SyncLog.status == "running").all()
        for log in stale_logs:
            log.status = "failed"
            log.error = "Service restarted during execution"
            from datetime import datetime, timezone
            log.finished_at = datetime.now(timezone.utc)
            logger.info("Marked stale log %d (task %d) as failed", log.id, log.task_id)
        db.commit()

        # Re-queue any tasks with last_status='queued' from previous session
        queued_tasks = db.query(SyncTask).filter(SyncTask.last_status == "queued").all()
        if queued_tasks:
            logger.info("Found %d queued tasks from previous session, will be picked up by queue runner", len(queued_tasks))

        if stale_tasks or stale_logs:
            logger.info("Cleaned %d stale tasks, %d stale logs", len(stale_tasks), len(stale_logs))
    finally:
        db.close()

    logger.info("Starting scheduler...")
    from app.scheduler import start_scheduler
    start_scheduler()

    # Start queue runner as asyncio background task (shares main event loop)
    from app.queue_runner import start_queue_runner
    start_queue_runner()

    # Event loop watchdog: logs a warning when the loop stalls (diagnostics
    # for anything that blocks the loop and would trip the liveness probe).
    watchdog_task = asyncio.create_task(_watch_event_loop())

    # Skopeo version probe (worker thread, cached): startup visibility plus
    # the value behind GET /api/ready → checks.skopeo.version.
    try:
        from app.sync_engine import _get_skopeo_version
        await _get_skopeo_version()
    except Exception:
        logger.warning("skopeo version probe failed", exc_info=True)

    logger.info("MirrorX started on %s:%d", settings.HOST, settings.PORT)
    yield

    watchdog_task.cancel()
    try:
        await watchdog_task
    except asyncio.CancelledError:
        pass

    logger.info("Shutting down scheduler...")
    stop_scheduler()
    from app.queue_runner import stop_queue_runner as stop_qr
    await stop_qr()
    logger.info("MirrorX stopped")


# ── App ───────────────────────────────────────────────────────

app = FastAPI(
    title="MirrorX",
    summary="Container image synchronization powered by skopeo",
    description="""
MirrorX creates, queues, schedules and monitors container image sync tasks.

## API workflow

1. Create a once, scheduled, or repo task under `/api/tasks`, or use the
   simplified `/api/agent/import` endpoint.
2. Treat creation/queueing success as asynchronous acceptance, not sync completion.
3. Poll `/api/agent/status/{task_id}` or `/api/tasks/{task_id}` until
   `last_status` is no longer `queued` or `running`.
4. Read persisted logs or stream a running task with `text/event-stream`.

The Agent navigation is available at `/llms.txt` and `/llms-full.txt` in the
web deployment. MirrorX management APIs do not currently authenticate users;
protect public deployments with a trusted gateway and network policy.
Registry credentials in `auth.json` are only used for outbound skopeo access.
""",
    version=settings.APP_VERSION,
    lifespan=lifespan,
    openapi_tags=[
        {
            "name": "sync-tasks",
            "description": "Task CRUD, queue actions, scheduling, repo children, and logs.",
        },
        {
            "name": "agent-api",
            "description": "Simplified image import and status polling for automation and AI agents.",
        },
        {
            "name": "system",
            "description": "Service discovery, liveness, and dependency readiness.",
        },
    ],
)

# ── CORS Configuration (security fix) ──────────────────────────

cors_origins = settings.cors_origins_list
allow_credentials = False if cors_origins == ["*"] else True

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=allow_credentials,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Request-ID"],
    expose_headers=["X-Request-ID", "Retry-After"],
)

# ── Security Headers Middleware ───────────────────────────────

@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Add security headers to all responses."""
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response

# ── Rate Limiting Middleware ──────────────────────────────────

@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    """Rate limit requests per client IP."""
    # Skip rate limiting for health checks
    if request.url.path in ("/api/health", "/api/ready", "/health"):
        return await call_next(request)

    client_id = request.client.host if request.client else "unknown"
    if not _check_rate_limit(client_id):
        request_id = getattr(request.state, "request_id", "")
        return JSONResponse(
            status_code=429,
            content={
                "error": {
                    "code": "RATE_LIMITED",
                    "message": "Too many requests",
                    "details": {},
                },
                "request_id": request_id,
            },
            headers={"X-Request-ID": request_id, "Retry-After": "60"},
        )
    return await call_next(request)


# ── Request ID Middleware ─────────────────────────────────────

# Registered last so it is the outermost middleware: rate-limit and error
# responses can then use the same generated/caller-provided ID.
@app.middleware("http")
async def add_request_id(request: Request, call_next):
    """Propagate one request ID through state, response body, and headers."""
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response

# ── Global Exception Handlers ─────────────────────────────────

@app.exception_handler(MirrorXError)
async def mirrorx_exception_handler(request: Request, exc: MirrorXError):
    """Handle all MirrorX domain errors with consistent response format."""
    request_id = getattr(request.state, "request_id", request.headers.get("X-Request-ID", ""))
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            },
            "request_id": request_id,
        },
        headers={"X-Request-ID": request_id},
    )

@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    """Handle unexpected errors with safe generic response."""
    request_id = getattr(request.state, "request_id", request.headers.get("X-Request-ID", ""))
    logging.exception("Unexpected error: %s", exc)
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred",
            },
            "request_id": request_id,
        },
        headers={"X-Request-ID": request_id},
    )

# ── Routes ────────────────────────────────────────────────────

from app.features.tasks.controller import router as tasks_router  # noqa: E402
from app.api.agent import router as agent_router  # noqa: E402

app.include_router(tasks_router, prefix="/api")
app.include_router(agent_router, prefix="/api")


@app.get(
    "/api",
    response_model=ApiDiscoveryResponse,
    tags=["system"],
    summary="Discover MirrorX API and Agent documentation",
)
def api_discovery():
    """Return stable, deployment-relative links for humans and agents."""
    return ApiDiscoveryResponse(version=settings.APP_VERSION, links=ApiLinks())


@app.get("/api/health", response_model=HealthResponse, tags=["system"])
async def health_check_api():
    """Health check endpoint for Kubernetes liveness probes."""
    return {
        "status": "ok",
        "version": settings.APP_VERSION,
        "default_target_registry": settings.DEFAULT_TARGET_REGISTRY,
    }

@app.get("/health", response_model=HealthResponse, tags=["system"])
async def health_check_root():
    """Health check endpoint for Kubernetes liveness probes."""
    return {
        "status": "ok",
        "version": settings.APP_VERSION,
        "default_target_registry": settings.DEFAULT_TARGET_REGISTRY,
    }


@app.get(
    "/api/ready",
    response_model=ReadinessResponse,
    tags=["system"],
    responses={503: {"model": ReadinessResponse, "description": "One or more dependencies are not ready"}},
)
def readiness_check():
    """Readiness check endpoint for Kubernetes readiness probes.

    Checks:
    - Database connection
    - Scheduler status
    - skopeo availability
    """
    checks = {}

    # Check database
    try:
        from app.database import engine
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = {"status": "ok"}
    except Exception as exc:
        checks["database"] = {"status": "failed", "error": str(exc)}

    # Check scheduler
    try:
        from app.scheduler import scheduler
        checks["scheduler"] = {"status": "ok" if scheduler.running else "stopped"}
    except Exception as exc:
        checks["scheduler"] = {"status": "failed", "error": str(exc)}

    # Check skopeo (version probed once at startup; "unknown" before that)
    from app.sync_engine import _skopeo_version_cache
    skopeo_path = shutil.which(settings.SKOPEO_PATH)
    checks["skopeo"] = {
        "status": "ok" if skopeo_path else "not_found",
        "version": _skopeo_version_cache or "unknown",
    }

    # Determine overall status
    all_ok = all(
        c.get("status") in ("ok", "running")
        for c in checks.values()
    )

    status_code = 200 if all_ok else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ok" if all_ok else "degraded",
            "version": settings.APP_VERSION,
            "checks": checks,
        },
    )
