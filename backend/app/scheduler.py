"""APScheduler-based task scheduler.

Manages cron-scheduled sync jobs using execution.execute_sync() as the
shared sync logic. APScheduler's BackgroundScheduler runs in a daemon thread,
so we submit coroutines to FastAPI's main event loop via run_coroutine_threadsafe().
This ensures asyncio.Semaphore in execute_sync() works correctly — all coroutines
share the same event loop.
"""

import asyncio
import logging

from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from cron_descriptor import get_description
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import SyncTask

logger = logging.getLogger(__name__)

ASIA_SHANGHAI = ZoneInfo("Asia/Shanghai")

scheduler = BackgroundScheduler(daemon=True, timezone=ASIA_SHANGHAI)

# Reference to FastAPI's main event loop (set during lifespan startup)
_main_loop: asyncio.AbstractEventLoop | None = None


def set_main_loop(loop: asyncio.AbstractEventLoop) -> None:
    """Store the main event loop reference for run_coroutine_threadsafe."""
    global _main_loop
    _main_loop = loop
    logger.info("Scheduler: main event loop reference stored")


def _validate_cron(cron_expr: str) -> bool:
    """Validate a cron expression by attempting to create a CronTrigger."""
    try:
        parts = cron_expr.split()
        if len(parts) not in (5, 6):
            return False
        CronTrigger.from_crontab(cron_expr, timezone=ASIA_SHANGHAI)
        return True
    except (ValueError, TypeError):
        return False


def get_cron_description(cron_expr: str) -> str:
    """Return a human-readable description of a cron expression."""
    try:
        return get_description(cron_expr)
    except Exception:
        return cron_expr


def _sync_and_log_wrapper(task_id: int) -> None:
    """Submit execute_sync to the main event loop from APScheduler's daemon thread.

    Uses run_coroutine_threadsafe() instead of asyncio.run() to ensure the
    coroutine runs in FastAPI's main loop — the same loop where the
    asyncio.Semaphore was created. asyncio.run() creates a separate loop
    and would cause RuntimeError: "Task got Future attached to a different loop".
    """
    if _main_loop is None:
        logger.error("Scheduler: main loop not set, cannot dispatch task %d", task_id)
        return

    from app.execution import execute_sync
    future = asyncio.run_coroutine_threadsafe(execute_sync(task_id), _main_loop)
    # Block until the sync completes (APScheduler expects synchronous callback)
    try:
        future.result(timeout=7200)  # 2-hour timeout, matches SYNC_TIMEOUT
    except Exception as exc:
        logger.exception("Scheduler: task %d execution failed: %s", task_id, exc)


# ── Scheduler management ──────────────────────────────────────


def start_scheduler() -> None:
    """Start the background scheduler and restore jobs from the database."""
    if not scheduler.running:
        scheduler.start()
    restore_jobs()


def stop_scheduler(wait: bool = True, timeout: int = 30) -> None:
    """Gracefully shut down the scheduler."""
    if scheduler.running:
        logger.info("Scheduler shutdown initiated...")
        scheduler.shutdown(wait=wait)
        logger.info("Scheduler shutdown complete")


def restore_jobs() -> None:
    """Load all active scheduled tasks from DB and schedule them (skip one-time tasks)."""
    db: Session = SessionLocal()
    try:
        tasks = db.query(SyncTask).filter(
            SyncTask.status == "active",
            SyncTask.task_type == "scheduled",
        ).all()
        for task in tasks:
            _add_job_to_scheduler(task.id, task.schedule)
        logger.info("Restored %d scheduled tasks", len(tasks))
    except Exception:
        logger.exception("Failed to restore scheduled tasks")
    finally:
        db.close()


def _add_job_to_scheduler(task_id: int, cron_expr: str) -> None:
    """Add or replace a cron job in the scheduler."""
    job_id = f"sync_task_{task_id}"

    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)

    scheduler.add_job(
        _sync_and_log_wrapper,
        trigger=CronTrigger.from_crontab(cron_expr, timezone=ASIA_SHANGHAI),
        args=[task_id],
        id=job_id,
        replace_existing=True,
        max_instances=1,
        misfire_grace_time=300,
        coalesce=True,
    )
    logger.info("Scheduled task %d with cron '%s'", task_id, cron_expr)


def add_job(task_id: int, cron_expr: str) -> None:
    """Public API: schedule a new task."""
    _add_job_to_scheduler(task_id, cron_expr)


def remove_job(task_id: int) -> None:
    """Public API: remove a scheduled task."""
    job_id = f"sync_task_{task_id}"
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
        logger.info("Removed scheduled task %d", task_id)


def resume_job(task_id: int, cron_expr: str) -> None:
    """Public API: resume a previously paused task."""
    _add_job_to_scheduler(task_id, cron_expr)
