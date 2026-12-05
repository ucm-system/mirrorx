"""Service layer for task business logic.

Handles task lifecycle management, validation, and coordination
with scheduler. No HTTP types - only domain logic.
"""

import asyncio
import logging
from typing import Optional, List, Tuple

from sqlalchemy.orm import Session

from app.core.errors import InvalidCronError, TaskNotFoundError, TaskAlreadyPausedError, TaskAlreadyActiveError, TaskCannotRunError, ValidationError
from app.models import SyncLog, SyncTask
from app.features.tasks.repository import TaskRepository
from app.schemas import TaskCreate, TaskUpdate, TaskStatus

logger = logging.getLogger(__name__)


class TaskService:
    """Business logic layer for sync tasks."""

    def __init__(self, db: Session):
        self.db = db
        self.repo = TaskRepository(db)

    def create_task(self, data: TaskCreate, enqueue_once: bool = True) -> SyncTask:
        """Create a new sync task.

        scheduled: status='active', registered in APScheduler (cron required).
        repo: cron required only for scheduled repetition; a cron-less repo
              task runs once immediately (queued, like one-time tasks).
        once: status='active', last_status='queued' when ``enqueue_once`` is
              true. Agent imports can opt out and explicitly run the task later.
        """
        task_type = data.task_type.value if data.task_type else "scheduled"

        # Validate cron for scheduled/repo tasks (cron-less repo = run once)
        from app.scheduler import _validate_cron
        if task_type == "scheduled":
            if not data.schedule or not _validate_cron(data.schedule):
                raise InvalidCronError(data.schedule or "")
        elif task_type == "repo" and data.schedule:
            if not _validate_cron(data.schedule):
                raise InvalidCronError(data.schedule)

        if task_type == "repo":
            if not data.source_repo or not data.target_repo:
                raise ValidationError("仓库同步任务需要填写源仓库和目标仓库", field="source_repo")
            if (data.repo_scope or "image").lower() not in ("image", "namespace"):
                raise ValidationError("repo_scope 必须是 image 或 namespace", field="repo_scope")
        else:
            if not data.source_image or not data.target_image:
                raise ValidationError("请填写源镜像和目标镜像", field="source_image")

        # Create task in database
        task = self.repo.create(data)

        # One-time semantics: active 'once' tasks and cron-less repo tasks are
        # queued by default. Agent imports may create a once task without
        # queueing it; no second run_task call is needed when queueing is on.
        if task.status == "active" and (
            (task_type == "once" and enqueue_once)
            or (task_type == "repo" and not task.schedule)
        ):
            task.last_status = "queued"
            self.db.commit()
            self.db.refresh(task)

        # Schedule if active, cron-backed and not a one-off
        if task.status == "active" and task.task_type in ("scheduled", "repo") and task.schedule:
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

                if task_type == "repo":
                    raise ValidationError("仓库同步任务不支持批量创建", field="task_type")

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
        parent_id: Optional[int] = None,
    ) -> Tuple[List[SyncTask], int]:
        """List tasks with pagination."""
        return self.repo.list(skip, limit, status, last_status, task_type, search, parent_id)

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
            if task.status == "active" and task.task_type in ("scheduled", "repo") and task.schedule:
                if old_status == "paused":
                    resume_job(task_id, task.schedule)
                else:
                    remove_job(task_id)
                    add_job(task_id, task.schedule)
            else:
                remove_job(task_id)

        return task

    def delete_task(self, task_id: int) -> None:
        """Delete a task and remove from scheduler.

        A queued task is cancelled first so the queue runner never dispatches
        it; a running task is cancelled and awaited so the background sync
        actually stops (previously it would keep running after deletion).
        Deleting a repo task cascades to its child tasks (they are cancelled
        if running, unqueued if queued).
        """
        task = self.repo.get(task_id)
        if not task:
            raise TaskNotFoundError(task_id)

        if task.task_type == "repo":
            self._cancel_children(task_id)

        if task.last_status == "queued":
            task.last_status = "cancelled"
            self.db.commit()
            logger.info("Task %d was queued, cancelled before delete", task_id)
        elif task.last_status == "running":
            from app.execution import cancel_and_wait
            if not cancel_and_wait(task_id, timeout=10.0):
                raise TaskCannotRunError(task_id, "任务正在运行且未能取消，请稍后重试")
            logger.info("Task %d was running, cancelled before delete", task_id)

        from app.scheduler import remove_job
        remove_job(task_id)
        self.repo.delete(task)
        logger.info("Deleted task %d", task_id)

    def _cancel_children(self, parent_id: int) -> None:
        """Cancel running + bulk-delete all children of a repo task (fast)."""
        # Running children are at most MAX_CONCURRENT (3); cancel-and-wait each.
        for cid in self.repo.running_child_ids(parent_id):
            from app.execution import cancel_and_wait
            if not cancel_and_wait(cid, timeout=10.0):
                raise TaskCannotRunError(parent_id, "子任务正在运行且未能取消，请稍后重试")
        # Bulk-delete all children (queued/success/failed/cancelled) + logs in 2 SQL.
        count = self.repo.delete_children(parent_id)
        if count:
            logger.info("Deleted %d child tasks of parent %d", count, parent_id)

    def cancel_all_children(self, parent_id: int) -> int:
        """Cancel all queued/running children of a repo task (keep history)."""
        parent = self.repo.get(parent_id)
        if not parent:
            raise TaskNotFoundError(parent_id)
        for cid in self.repo.running_child_ids(parent_id):
            from app.execution import cancel_and_wait
            if not cancel_and_wait(cid, timeout=10.0):
                raise TaskCannotRunError(parent_id, "子任务正在运行且未能取消，请稍后重试")
        count = self.repo.cancel_queued_children(parent_id)
        logger.info("Cancelled %d queued children of parent %d", count, parent_id)
        return count

    def delete_all_children(self, parent_id: int) -> int:
        """Delete all children of a repo task (keep the parent)."""
        parent = self.repo.get(parent_id)
        if not parent:
            raise TaskNotFoundError(parent_id)
        for cid in self.repo.running_child_ids(parent_id):
            from app.execution import cancel_and_wait
            if not cancel_and_wait(cid, timeout=10.0):
                raise TaskCannotRunError(parent_id, "子任务正在运行且未能取消，请稍后重试")
        count = self.repo.delete_children(parent_id)
        logger.info("Deleted %d child tasks of parent %d", count, parent_id)
        return count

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
        # A task queued for execution must not start after being paused:
        # clear the queued marker so the queue runner skips it.
        if task.last_status == "queued":
            task.last_status = ""
            self.db.commit()
            logger.info("Task %d was queued, cleared queue marker after pause", task_id)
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
        if task.task_type in ("scheduled", "repo") and task.schedule:
            resume_job(task_id, task.schedule)
        task = self.repo.update_status(task, "active")
        logger.info("Resumed task %d", task_id)
        return task

    def run_task(self, task_id: int, force_full: bool = False) -> None:
        """Queue a task for execution - set last_status='queued'.

        Validates task state before queueing:
        - Task must exist
        - Task must be active (not paused/completed)
        - Task must not already be running or queued

        The queue runner will pick it up and start sync. For repo tasks,
        force_full skips the target-side incremental diff on the next run
        (re-syncs every tag even if it already exists on the target).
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
        if force_full:
            from app.execution import request_force_full
            request_force_full(task_id)
        logger.info("Task %d queued for execution (force_full=%s)", task_id, force_full)

    def batch_delete(self, ids: list[int]) -> dict:
        """Delete multiple tasks. Repo parents cascade to their children."""
        results = []
        succeeded = 0
        for tid in ids:
            try:
                self.delete_task(tid)
                results.append({"id": tid, "success": True, "error": None})
                succeeded += 1
            except Exception as e:
                results.append({"id": tid, "success": False, "error": str(e)})
                logger.warning("Batch delete: task %d failed: %s", tid, e)
        return {
            "total": len(ids),
            "succeeded": succeeded,
            "failed": len(ids) - succeeded,
            "results": results,
        }

    async def batch_cancel(self, ids: list[int]) -> dict:
        """Cancel multiple queued/running tasks."""
        results = []
        succeeded = 0
        for tid in ids:
            try:
                await self.cancel_task(tid)
                results.append({"id": tid, "success": True, "error": None})
                succeeded += 1
            except Exception as e:
                results.append({"id": tid, "success": False, "error": str(e)})
                logger.warning("Batch cancel: task %d failed: %s", tid, e)
        return {
            "total": len(ids),
            "succeeded": succeeded,
            "failed": len(ids) - succeeded,
            "results": results,
        }

    async def cancel_task(self, task_id: int) -> str:
        """Cancel a queued or running task. Returns a human-readable result.

        - queued: unqueued directly (last_status='cancelled'), may run again later
        - running: cancels the asyncio task and waits for it to stop; the
          execution pipeline persists last_status='cancelled'
        - otherwise: raises TaskCannotRunError
        """
        from app.execution import cancel_sync, get_active_task

        task = self.repo.get(task_id)
        if not task:
            raise TaskNotFoundError(task_id)

        if task.last_status == "queued":
            task.last_status = "cancelled"
            self.db.commit()
            logger.info("Task %d cancelled while queued", task_id)
            return "任务已取消（排队中移除）"

        # The execution registry is the source of truth for "is it actually
        # running" - last_status alone can lag behind (e.g. task just finished).
        if get_active_task(task_id) is None:
            raise TaskCannotRunError(task_id, "task is not running or queued")

        if not await cancel_sync(task_id, timeout=10.0):
            raise TaskCannotRunError(task_id, "unable to cancel: task did not stop in time, retry later")

        # The cancellation handler in execute_sync already persisted the final
        # state. Only fall back to 'cancelled' if the task is still marked
        # running (e.g. it finished naturally between our check and the cancel).
        self.db.refresh(task)
        if task.last_status == "running":
            task.last_status = "cancelled"
            self.db.commit()
        logger.info("Task %d cancelled while running", task_id)
        return "任务已取消"

    def batch_run_tasks(self, task_ids: Optional[List[int]] = None) -> dict:
        """Queue tasks for execution.

        Without ``task_ids``: queue every eligible active task (skips already
        queued/running tasks and succeeded one-time tasks, matching the bulk
        run-all behavior).

        With ``task_ids``: queue exactly the requested tasks and report
        per-item results like batch delete/cancel. Explicit selection follows
        single-run semantics, so re-running a succeeded once task is allowed.

        Queue runner picks tasks up one by one, respecting MAX_CONCURRENT_SYNCS=3.
        Pure DB update - no asyncio.create_task.
        """
        if task_ids is None:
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
            return {
                "total": count,
                "succeeded": count,
                "failed": 0,
                "results": [],
            }

        results = []
        succeeded = 0
        for task_id in task_ids:
            task = self.repo.get(task_id)
            if not task:
                results.append({"id": task_id, "success": False, "error": f"Task {task_id} not found"})
                continue
            if task.status == "paused":
                results.append({"id": task_id, "success": False, "error": "task is paused — resume it first"})
                continue
            if task.last_status in ("running", "queued"):
                results.append({"id": task_id, "success": False, "error": f"task is already {task.last_status}"})
                continue
            task.last_status = "queued"
            results.append({"id": task_id, "success": True, "error": None})
            succeeded += 1
        self.db.commit()
        logger.info("Batch run: queued %d/%d selected tasks", succeeded, len(task_ids))
        return {
            "total": len(task_ids),
            "succeeded": succeeded,
            "failed": len(task_ids) - succeeded,
            "results": results,
        }

    async def _run_task_async(self, task_id: int, force: bool = False) -> None:
        """Execute sync task (internal use by queue runner only)."""
        from app.execution import execute_sync
        await execute_sync(task_id, force=force)