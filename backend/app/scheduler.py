"""APScheduler-based task scheduler.

Manages cron-scheduled sync jobs. On each cron fire, the task is simply
enqueued (last_status='queued') in the database; the queue runner picks it
up and executes it through the shared execute_sync() logic, respecting the
same FIFO order and 3-slot concurrency limit as manually queued tasks.
"""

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
    """Enqueue a cron-fired task for execution by the queue runner.

    Pure DB write: sets last_status='queued' so the queue runner dispatches
    the task on its next poll. This keeps a single execution path (and a
    single FIFO order) for scheduled and manually queued tasks alike.
    """
    db = SessionLocal()
    try:
        task = db.get(SyncTask, task_id)
        if not task:
            logger.warning("Scheduler: task %d not found, skipping", task_id)
            return
        if task.status != "active":
            logger.info("Scheduler: task %d is %s, skipping enqueue", task_id, task.status)
            return
        if task.last_status in ("running", "queued"):
            logger.info("Scheduler: task %d already %s, skipping enqueue", task_id, task.last_status)
            return
        task.last_status = "queued"
        db.commit()
        logger.info("Scheduler: task %d queued for execution", task_id)
    except Exception:
        logger.exception("Scheduler: failed to enqueue task %d", task_id)
    finally:
        db.close()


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
            SyncTask.task_type.in_(["scheduled", "repo"]),
            SyncTask.schedule.isnot(None),
            SyncTask.schedule != "",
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
