"""Shared sync execution logic.

Single source of truth for running a sync task and persisting results.
Used by both the scheduler and the queue runner.

Concurrency control: Maximum 3 simultaneous sync operations.
Additional tasks wait in DB (last_status='queued') and are picked up
by the queue runner when slots become available.
"""

import asyncio
import logging
import threading
from collections import deque
from datetime import datetime, timezone

from app.config import settings
from app.database import SessionLocal
from app.models import SyncLog, SyncTask
from app.sync_engine import sync_image

logger = logging.getLogger(__name__)

# ── Concurrency Control ────────────────────────────────────────

# Maximum concurrent sync operations
MAX_CONCURRENT_SYNCS = 3

# Semaphore to limit concurrent executions (must be used in the same event loop)
_sync_semaphore = asyncio.Semaphore(MAX_CONCURRENT_SYNCS)

# Track currently running tasks: {task_id: started_at}
_running_tasks: dict[int, datetime] = {}
_running_tasks_lock = threading.Lock()


def get_running_count() -> int:
    """Return the number of currently running sync tasks."""
    with _running_tasks_lock:
        return len(_running_tasks)


def get_running_tasks() -> list[int]:
    """Return list of currently running task IDs."""
    with _running_tasks_lock:
        return list(_running_tasks.keys())


def can_start_sync() -> bool:
    """Check if we can start a new sync (under concurrency limit)."""
    return get_running_count() < MAX_CONCURRENT_SYNCS


# ── Stream Buffers for Real-time Logs ─────────────────────────────

# In-memory log buffers for real-time streaming: {task_id: deque[str]}
_stream_buffers: dict[int, deque] = {}
_stream_lock = threading.Lock()


def get_stream_buffer(task_id: int) -> deque | None:
    """Return the log buffer for a task (returns None if not running)."""
    with _stream_lock:
        return _stream_buffers.get(task_id)


def create_stream_buffer(task_id: int) -> deque:
    """Create a new stream buffer for a task (called when sync starts)."""
    with _stream_lock:
        if task_id not in _stream_buffers:
            _stream_buffers[task_id] = deque(maxlen=5000)
        return _stream_buffers[task_id]


def clear_stream_buffer(task_id: int) -> None:
    """Clear the log buffer after a sync completes."""
    with _stream_lock:
        _stream_buffers.pop(task_id, None)


async def execute_sync(task_id: int, on_output=None, force: bool = False, pre_started: bool = False) -> None:
    """Execute a single sync operation with concurrency control.

    1. Acquire execution slot (wait if max concurrent reached)
    2. Check if task is already running (prevent double execution)
    3. Load task from DB
    4. Call sync_image() with optional real-time output callback
    5. Update task metadata (last_run_time, last_status)
    6. Create SyncLog entry
    7. Send webhook on failure
    8. Release execution slot

    Args:
        task_id: ID of the SyncTask to execute
        on_output: Optional callable(line: str) -> None for real-time output
        force: If True, execute regardless of task status (for manual runs)
        pre_started: If True, queue_runner already set last_status='running'
                     in DB — skip the status update to avoid overwriting.
    """
    # ── Concurrency Control ──────────────────────────────────────
    logger.info(
        "Task %d requesting sync slot (running: %d)",
        task_id, get_running_count()
    )

    async with _sync_semaphore:
        # ── Check for double execution ────────────────────────────
        with _running_tasks_lock:
            if task_id in _running_tasks:
                logger.warning("Task %d is already running, skipping duplicate dispatch", task_id)
                # If pre_started, revert DB status from 'running' back to 'failed'
                # to prevent the task from being stuck forever
                if pre_started:
                    _revert_pre_started(task_id)
                return  # return inside semaphore — slot is released correctly
            started_at = datetime.now(timezone.utc)
            _running_tasks[task_id] = started_at

        logger.info(
            "Task %d acquired sync slot (now running: %d)",
            task_id, get_running_count()
        )

        # ── Execute Sync ────────────────────────────────────────
        db = SessionLocal()
        try:
            task = db.get(SyncTask, task_id)
            if not task:
                logger.error("Task %d not found, cannot sync", task_id)
                # If pre_started, the queue runner already set last_status='running'
                # but the task was deleted — no DB row exists, nothing to revert
                return

            # Skip if not active (unless force=True for manual execution)
            if not force and task.status != "active":
                logger.info("Task %d is %s, skipping scheduled sync", task_id, task.status)
                # If we pre_started this task but it's now paused/completed,
                # revert DB status so it doesn't stay stuck as 'running'
                if pre_started:
                    task.last_status = "failed"
                    db.commit()
                    logger.info("Reverted pre_started task %d to 'failed' (status=%s)", task_id, task.status)
                return

            # Update task metadata before starting
            # If queue_runner already set last_status='running', skip this update
            task.last_run_time = started_at
            if not pre_started:
                task.last_status = "running"
            db.commit()

            # Create running log entry (will be updated on completion)
            running_log = SyncLog(
                task_id=task_id,
                started_at=started_at,
                status="running",
            )
            db.add(running_log)
            db.commit()

            def _output_cb(line: str) -> None:
                """Append to stream buffer and call external callback."""
                with _stream_lock:
                    buf = _stream_buffers.get(task_id)
                    if buf is not None:
                        buf.append(line)
                    else:
                        logger.warning("Stream buffer not found for task %d", task_id)
                if on_output:
                    on_output(line)

            # Create stream buffer before starting
            create_stream_buffer(task_id)

            result = await sync_image(
                source=task.source_image,
                target=task.target_image,
                src_tls_verify=task.src_tls_verify,
                dest_tls_verify=task.dest_tls_verify,
                on_output=_output_cb,
            )

            # Update task metadata
            task.last_run_time = result.started_at
            task.last_status = "success" if result.success else "failed"
            db.commit()

            # Update running log to completed
            running_log.finished_at = result.finished_at
            running_log.status = "success" if result.success else "failed"
            running_log.output = result.output
            running_log.error = result.error
            db.commit()

            # Send webhook notification on failure
            if not result.success and settings.WEBHOOK_URL:
                await _send_webhook(task, running_log)

            logger.info(
                "Task %d sync completed: %s", task_id,
                "success" if result.success else "failed",
            )

        except asyncio.CancelledError:
            # CancelledError is BaseException subclass (Python 3.9+),
            # not caught by `except Exception`. Must handle explicitly.
            logger.warning("Task %d sync was cancelled (service shutdown)", task_id)
            # Try to update task/log status using a fresh DB session
            # (original session may be in a bad state)
            recovery_db = SessionLocal()
            try:
                recovery_task = recovery_db.get(SyncTask, task_id)
                if recovery_task:
                    recovery_task.last_status = "failed"
                    recovery_db.commit()
                if 'running_log' in locals() and running_log.id:
                    recovery_log = recovery_db.get(SyncLog, running_log.id)
                    if recovery_log:
                        recovery_log.status = "failed"
                        recovery_log.finished_at = datetime.now(timezone.utc)
                        recovery_log.error = "Task cancelled (service shutdown)"
                        recovery_db.commit()
            except Exception:
                logger.exception("Recovery DB update failed for cancelled task %d", task_id)
            finally:
                recovery_db.close()
            # Re-raise CancelledError so it propagates correctly
            raise

        except BaseException as exc:
            # Catch all remaining non-Exception base exceptions
            logger.exception("Unexpected error during sync of task %d: %s", task_id, exc)
            # Use fresh DB session for recovery (original may be corrupted)
            recovery_db = SessionLocal()
            try:
                recovery_task = recovery_db.get(SyncTask, task_id)
                if recovery_task:
                    recovery_task.last_status = "failed"
                    recovery_db.commit()
                if 'running_log' in locals() and running_log.id:
                    recovery_log = recovery_db.get(SyncLog, running_log.id)
                    if recovery_log:
                        recovery_log.status = "failed"
                        recovery_log.finished_at = datetime.now(timezone.utc)
                        recovery_log.error = str(exc)
                        recovery_db.commit()
            except Exception:
                logger.exception("Recovery DB update failed for task %d", task_id)
            finally:
                recovery_db.close()
        finally:
            # Always clean up resources
            clear_stream_buffer(task_id)
            db.close()

            # ── Release Slot ───────────────────────────────────────
            with _running_tasks_lock:
                _running_tasks.pop(task_id, None)

            logger.info(
                "Task %d released sync slot (now running: %d)",
                task_id, get_running_count()
            )


def _revert_pre_started(task_id: int) -> None:
    """Revert a pre_started task from 'running' back to 'failed' in DB.

    Called when execute_sync returns early (duplicate check, task not found, etc.)
    and the queue runner had already set last_status='running' in DB.
    Without this revert, the task would stay stuck as 'running' forever.
    """
    recovery_db = SessionLocal()
    try:
        recovery_task = recovery_db.get(SyncTask, task_id)
        if recovery_task and recovery_task.last_status == "running":
            recovery_task.last_status = "failed"
            recovery_db.commit()
            logger.info("Reverted pre_started task %d from 'running' to 'failed'", task_id)
    except Exception:
        logger.exception("Failed to revert pre_started task %d", task_id)
    finally:
        recovery_db.close()


async def _send_webhook(task: SyncTask, log: SyncLog) -> None:
    """Send a failure notification to the configured webhook URL."""
    import aiohttp

    payload = {
        "event": "sync_failed",
        "task_id": task.id,
        "source_image": task.source_image,
        "target_image": task.target_image,
        "error": log.error,
        "time": log.finished_at.isoformat() if log.finished_at else None,
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                settings.WEBHOOK_URL,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=settings.WEBHOOK_TIMEOUT),
            ) as resp:
                if resp.status < 400:
                    logger.info("Webhook notification sent for task %d", task.id)
                else:
                    logger.warning("Webhook returned %d for task %d", resp.status, task.id)
    except Exception as exc:
        logger.error("Failed to send webhook for task %d: %s", task.id, exc)