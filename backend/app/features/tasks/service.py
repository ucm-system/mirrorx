"""Service layer for task business logic.

Handles task lifecycle management, validation, and coordination
with scheduler. No HTTP types - only domain logic.
"""

import asyncio
import logging
from typing import Optional, List, Tuple

from sqlalchemy.orm import Session

from app.core.errors import InvalidCronError, TaskNotFoundError, TaskAlreadyPausedError, TaskAlreadyActiveError, TaskCannotRunError
from app.models import SyncLog, SyncTask
from app.features.tasks.repository import TaskRepository
from app.schemas import TaskCreate, TaskUpdate, TaskStatus

logger = logging.getLogger(__name__)


class TaskService:
    """Business logic layer for sync tasks."""

    def __init__(self, db: Session):
        self.db = db
        self.repo = TaskRepository(db)

    def create_task(self, data: TaskCreate) -> SyncTask:
        """Create a new sync task.

        Scheduled tasks: status='active', registered in APScheduler.
        One-time tasks: status='active', last_status='queued' (picked up by queue runner).
        """
        task_type = data.task_type.value if data.task_type else "scheduled"

        # Validate cron for scheduled tasks
        if task_type == "scheduled":
            from app.scheduler import _validate_cron
            if not data.schedule or not _validate_cron(data.schedule):
                raise InvalidCronError(data.schedule or "")

        # Create task in database
        task = self.repo.create(data)

        # One-time tasks: mark last_status as 'queued' for queue runner
        if task.task_type == "once" and task.status == "active":
            task.last_status = "queued"
            self.db.commit()
            self.db.refresh(task)

        # Schedule if active and scheduled type
        if task.status == "active" and task.task_type == "scheduled":
            from app.scheduler import add_job
            add_job(task.id, task.schedule)

        logger.info("Created task %d: %s -> %s (status=%s, last_status=%s)", task.id, task.source_image, task.target_image, task.status, task.last_status)
        return task

    def batch_create_tasks(self, tasks_data: list) -> dict:
        """Batch create multiple sync tasks - pure DB inserts.

        One-time tasks: status='active', last_status='queued'.
        The queue runner will pick them up when a sync slot is available.
        No asyncio.create_task, no coroutine explosion.
        """
        from app.scheduler import _validate_cron, add_job

        created = []
        failed = []

        for idx, data in enumerate(tasks_data):
            try:
                task_type = data.task_type.value if data.task_type else "scheduled"

                # Validate cron for scheduled tasks
                if task_type == "scheduled":
                    if not data.schedule or not _validate_cron(data.schedule):
                        raise InvalidCronError(data.schedule or "")

                # Create task in database
                task = self.repo.create(data)

                # One-time tasks: mark last_status as 'queued' for queue runner
                if task.task_type == "once" and task.status == "active":
                    task.last_status = "queued"
                    self.db.commit()
                    self.db.refresh(task)

                # Schedule if active and scheduled type
                if task.status == "active" and task.task_type == "scheduled":
                    add_job(task.id, task.schedule)

                created.append(task)
                logger.info("Created task %d: %s -> %s (last_status=%s)", task.id, task.source_image, task.target_image, task.last_status)

            except Exception as e:
                failed.append({
                    "index": idx,
                    "error": str(e),
                    "task_data": {
                        "source_image": data.source_image,
                        "target_image": data.target_image,
                    }
                })
                logger.warning("Failed to create task at index %d: %s", idx, str(e))

        return {
            "created": created,
            "failed": failed,
            "total_requested": len(tasks_data),
            "total_created": len(created),
            "total_failed": len(failed),
        }

    def get_task(self, task_id: int) -> SyncTask:
        """Get a task by ID."""
        task = self.repo.get(task_id)
        if not task:
            raise TaskNotFoundError(task_id)
        return task

    def list_tasks(
        self,
        skip: int = 0,
        limit: int = 50,
        status: Optional[str] = None,
        last_status: Optional[str] = None,
        task_type: Optional[str] = None,
        search: Optional[str] = None,
    ) -> Tuple[List[SyncTask], int]:
        """List tasks with pagination."""
        return self.repo.list(skip, limit, status, last_status, task_type, search)

    def get_stats(self) -> dict:
        """Get global task statistics."""
        return self.repo.get_stats()

    def update_task(self, task_id: int, data: TaskUpdate) -> SyncTask:
        """Update a task with scheduling adjustments."""
        task = self.repo.get(task_id)
        if not task:
            raise TaskNotFoundError(task_id)

        # Validate cron if changing (skip empty strings for one-time tasks)
        if data.schedule is not None and data.schedule != "":
            from app.scheduler import _validate_cron
            if not _validate_cron(data.schedule):
                raise InvalidCronError(data.schedule)

        old_status = task.status
        task = self.repo.update(task, data)

        # Update scheduler based on changes
        from app.scheduler import add_job, remove_job, resume_job

        if data.schedule is not None or data.task_type is not None or (
            data.status is not None and old_status != task.status
        ):
            if task.status == "active" and task.task_type == "scheduled":
                if old_status == "paused":
                    resume_job(task_id, task.schedule)
                else:
                    remove_job(task_id)
                    add_job(task_id, task.schedule)
            else:
                remove_job(task_id)

        return task

    def delete_task(self, task_id: int) -> None:
        """Delete a task and remove from scheduler."""
        task = self.repo.get(task_id)
        if not task:
            raise TaskNotFoundError(task_id)

        from app.scheduler import remove_job
        remove_job(task_id)
        self.repo.delete(task)
        logger.info("Deleted task %d", task_id)

    def pause_task(self, task_id: int) -> SyncTask:
        """Pause a task."""
        task = self.repo.get(task_id)
        if not task:
            raise TaskNotFoundError(task_id)

        if task.status == "paused":
            raise TaskAlreadyPausedError(task_id)

        from app.scheduler import remove_job
        remove_job(task_id)
        task = self.repo.update_status(task, "paused")
        logger.info("Paused task %d", task_id)
        return task

    def resume_task(self, task_id: int) -> SyncTask:
        """Resume a paused task."""
        task = self.repo.get(task_id)
        if not task:
            raise TaskNotFoundError(task_id)

        if task.status == "active":
            raise TaskAlreadyActiveError(task_id)

        from app.scheduler import resume_job
        if task.task_type == "scheduled" and task.schedule:
            resume_job(task_id, task.schedule)
        task = self.repo.update_status(task, "active")
        logger.info("Resumed task %d", task_id)
        return task

    def run_task(self, task_id: int) -> None:
        """Queue a task for execution - set last_status='queued'.

        Validates task state before queueing:
        - Task must exist
        - Task must be active (not paused/completed)
        - Task must not already be running or queued

        The queue runner will pick it up and start sync.
        """
        task = self.repo.get(task_id)
        if not task:
            raise TaskNotFoundError(task_id)

        # State validation
        if task.status == "paused":
            raise TaskCannotRunError(task_id, "task is paused — resume it first")
        if task.status == "completed" and task.task_type == "once":
            raise TaskCannotRunError(task_id, "one-time task already completed")
        if task.last_status in ("running", "queued"):
            raise TaskCannotRunError(task_id, f"task is already {task.last_status}")

        # Set last_status to 'queued' - queue runner will dispatch
        task.last_status = "queued"
        self.db.commit()
        logger.info("Task %d queued for execution", task_id)

    def batch_run_tasks(self) -> int:
        """Queue all active tasks for execution.

        Sets last_status='queued' for tasks that are not already running/queued
        and whose status is 'active'. Excludes completed one-time tasks
        since they shouldn't be re-executed.

        Queue runner picks them up one by one, respecting MAX_CONCURRENT_SYNCS=3.
        Pure DB update - no asyncio.create_task.
        """
        active_tasks = self.repo.list(status="active")[0]
        count = 0
        for task in active_tasks:
            # Skip tasks that are already running/queued
            if task.last_status in ("running", "queued"):
                continue
            # Skip completed one-time tasks — they shouldn't be re-executed
            if task.task_type == "once" and task.last_status == "success":
                continue
            task.last_status = "queued"
            count += 1
        self.db.commit()
        logger.info("Queued %d tasks for execution", count)
        return count

    async def _run_task_async(self, task_id: int, force: bool = False) -> None:
        """Execute sync task (internal use by queue runner only)."""
        from app.execution import execute_sync
        await execute_sync(task_id, force=force)