"""Repository layer for task data access.

Handles all database CRUD operations for SyncTask and SyncLog.
No business logic - only data access.
"""

from __future__ import annotations

import logging
from typing import Optional, List, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SyncLog, SyncTask
from app.schemas import TaskCreate, TaskUpdate

logger = logging.getLogger(__name__)


class TaskRepository:
    """Data access layer for sync tasks."""

    def __init__(self, db: Session):
        self.db = db

    def get(self, task_id: int) -> Optional[SyncTask]:
        """Get a task by ID."""
        return self.db.get(SyncTask, task_id)

    def list(
        self,
        skip: int = 0,
        limit: int = 50,
        status: Optional[str] = None,
        last_status: Optional[str] = None,
        task_type: Optional[str] = None,
        search: Optional[str] = None,
        parent_id: Optional[int] = None,
    ) -> Tuple[List[SyncTask], int]:
        """List tasks with pagination and filtering.

        By default only top-level tasks (parent_id IS NULL) are returned -
        child tasks produced by repo-sync expansions are not mixed into the
        main list. Pass parent_id to list a parent's children.
        """
        query = self.db.query(SyncTask)

        if parent_id is not None:
            query = query.filter(SyncTask.parent_id == parent_id)
        else:
            query = query.filter(SyncTask.parent_id.is_(None))
        if status:
            query = query.filter(SyncTask.status == status)
        if last_status:
            query = query.filter(SyncTask.last_status == last_status)
        if task_type:
            # Support comma-separated values (e.g. "scheduled,repo") so the
            # "定时任务" filter can include repo-sync tasks.
            types = [t.strip() for t in task_type.split(",") if t.strip()]
            if len(types) == 1:
                query = query.filter(SyncTask.task_type == types[0])
            else:
                query = query.filter(SyncTask.task_type.in_(types))
        if search:
            pattern = f"%{search}%"
            query = query.filter(
                SyncTask.source_image.ilike(pattern)
                | SyncTask.target_image.ilike(pattern)
                | SyncTask.source_repo.ilike(pattern)
                | SyncTask.target_repo.ilike(pattern)
            )

        total = query.count()
        items = query.order_by(SyncTask.created_at.desc()).offset(skip).limit(limit).all()
        return items, total

    def get_children_counts(self, parent_ids: list[int]) -> dict[int, dict]:
        """Aggregate child task counts per parent, grouped by last_status.

        Returns {parent_id: {queued, running, success, failed, total}}.
        Used to show progress on repo-sync parent rows without N+1 queries.
        """
        if not parent_ids:
            return {}
        from sqlalchemy import func

        rows = self.db.query(
            SyncTask.parent_id,
            SyncTask.last_status,
            func.count(SyncTask.id),
        ).filter(
            SyncTask.parent_id.in_(parent_ids),
        ).group_by(SyncTask.parent_id, SyncTask.last_status).all()

        result: dict[int, dict] = {}
        for pid, status, count in rows:
            bucket = result.setdefault(pid, {"queued": 0, "running": 0, "success": 0, "failed": 0, "cancelled": 0, "total": 0})
            key = (status or "").lower()
            if key in bucket:
                bucket[key] = count
            bucket["total"] += count
        return result

    def running_child_ids(self, parent_id: int) -> list[int]:
        """IDs of currently-running children (at most MAX_CONCURRENT, for cancel-and-wait)."""
        return [r[0] for r in self.db.query(SyncTask.id).filter(
            SyncTask.parent_id == parent_id,
            SyncTask.last_status == "running",
        ).all()]

    def cancel_queued_children(self, parent_id: int) -> int:
        """Bulk-cancel queued children in one UPDATE. Returns affected count."""
        count = self.db.query(SyncTask).filter(
            SyncTask.parent_id == parent_id,
            SyncTask.last_status == "queued",
        ).update({"last_status": "cancelled"}, synchronize_session=False)
        self.db.commit()
        return count

    def delete_children(self, parent_id: int) -> int:
        """Batch-delete all children of a parent and their logs (bulk SQL)."""
        child_ids = select(SyncTask.id).where(SyncTask.parent_id == parent_id)
        self.db.query(SyncLog).filter(
            SyncLog.task_id.in_(child_ids)
        ).delete(synchronize_session=False)
        count = self.db.query(SyncTask).filter(
            SyncTask.parent_id == parent_id
        ).delete(synchronize_session=False)
        self.db.commit()
        return count

    def create(self, data: TaskCreate) -> SyncTask:
        """Create a new task."""
        task_type = data.task_type.value if data.task_type else "scheduled"
        task = SyncTask(
            source_image=data.source_image or "",
            target_image=data.target_image or "",
            schedule=data.schedule or "",
            task_type=task_type,
            status=data.status.value if data.status else "active",
            src_tls_verify=data.src_tls_verify if data.src_tls_verify is not None else True,
            dest_tls_verify=data.dest_tls_verify if data.dest_tls_verify is not None else True,
            source_repo=data.source_repo,
            target_repo=data.target_repo,
            repo_scope=data.repo_scope or ("image" if task_type == "repo" else None),
            tag_filter=data.tag_filter,
        )
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        return task

    def update(self, task: SyncTask, data: TaskUpdate) -> SyncTask:
        """Update an existing task."""
        update_data = data.model_dump(exclude_unset=True)
        # Convert enum values to strings
        if "task_type" in update_data and update_data["task_type"] is not None:
            update_data["task_type"] = update_data["task_type"].value
        if "status" in update_data and update_data["status"] is not None:
            update_data["status"] = update_data["status"].value

        for field, value in update_data.items():
            setattr(task, field, value)

        self.db.commit()
        self.db.refresh(task)
        return task

    def update_status(self, task: SyncTask, status: str) -> SyncTask:
        """Update task status."""
        task.status = status
        self.db.commit()
        self.db.refresh(task)
        return task

    def delete(self, task: SyncTask) -> None:
        """Delete a task."""
        self.db.delete(task)
        self.db.commit()

    def list_logs(self, task_id: int, limit: int = 50) -> List[SyncLog]:
        """Get execution logs for a task."""
        return (
            self.db.query(SyncLog)
            .filter(SyncLog.task_id == task_id)
            .order_by(SyncLog.started_at.desc())
            .limit(limit)
            .all()
        )

    def create_log(self, log: SyncLog) -> SyncLog:
        """Create a sync log entry."""
        self.db.add(log)
        self.db.commit()
        self.db.refresh(log)
        return log

    def get_active_scheduled_tasks(self) -> List[SyncTask]:
        """Get all active scheduled tasks for scheduler restore."""
        return self.db.query(SyncTask).filter(
            SyncTask.status == "active",
            SyncTask.task_type == "scheduled",
        ).all()

    def get_stats(self) -> dict:
        """Get global task statistics.

        Top-level tasks only (parent_id IS NULL) are counted in the main
        stats - child tasks produced by repo-sync would inflate the totals.
        Children are reported separately as 'children_total'.
        """
        from sqlalchemy import func

        parent_filter = SyncTask.parent_id.is_(None)

        # Total count (top-level only)
        total = self.db.query(func.count(SyncTask.id)).filter(parent_filter).scalar()

        # Status counts (top-level)
        status_counts = self.db.query(
            SyncTask.status,
            func.count(SyncTask.id)
        ).filter(parent_filter).group_by(SyncTask.status).all()

        status_dict = {s: c for s, c in status_counts}

        # Last execution status counts (top-level)
        last_status_counts = self.db.query(
            SyncTask.last_status,
            func.count(SyncTask.id)
        ).filter(
            parent_filter,
            SyncTask.last_status.isnot(None),
        ).group_by(SyncTask.last_status).all()

        last_status_dict = {s: c for s, c in last_status_counts}

        # Children (repo-sync expansion results), reported separately
        children_total = self.db.query(func.count(SyncTask.id)).filter(
            SyncTask.parent_id.isnot(None)
        ).scalar()

        return {
            "total": total or 0,
            "active": status_dict.get("active", 0),
            "queued": last_status_dict.get("queued", 0),
            "paused": status_dict.get("paused", 0),
            "completed": status_dict.get("completed", 0),
            "success": last_status_dict.get("success", 0),
            "failed": last_status_dict.get("failed", 0),
            "running": last_status_dict.get("running", 0),
            "children_total": children_total or 0,
        }