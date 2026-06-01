"""Repository layer for task data access.

Handles all database CRUD operations for SyncTask and SyncLog.
No business logic - only data access.
"""

import logging
from typing import Optional, List, Tuple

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
    ) -> Tuple[List[SyncTask], int]:
        """List tasks with pagination and filtering."""
        query = self.db.query(SyncTask)

        if status:
            query = query.filter(SyncTask.status == status)
        if last_status:
            query = query.filter(SyncTask.last_status == last_status)
        if task_type:
            query = query.filter(SyncTask.task_type == task_type)
        if search:
            pattern = f"%{search}%"
            query = query.filter(
                SyncTask.source_image.ilike(pattern) | SyncTask.target_image.ilike(pattern)
            )

        total = query.count()
        items = query.order_by(SyncTask.created_at.desc()).offset(skip).limit(limit).all()
        return items, total

    def create(self, data: TaskCreate) -> SyncTask:
        """Create a new task."""
        task_type = data.task_type.value if data.task_type else "scheduled"
        task = SyncTask(
            source_image=data.source_image,
            target_image=data.target_image,
            schedule=data.schedule or "",
            task_type=task_type,
            status=data.status.value if data.status else "active",
            src_tls_verify=data.src_tls_verify if data.src_tls_verify is not None else True,
            dest_tls_verify=data.dest_tls_verify if data.dest_tls_verify is not None else True,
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

        Returns:
            Dictionary with total, active, paused, completed counts
            and success/failed/running counts based on last_status
        """
        from sqlalchemy import func

        # Total count
        total = self.db.query(func.count(SyncTask.id)).scalar()

        # Status counts
        status_counts = self.db.query(
            SyncTask.status,
            func.count(SyncTask.id)
        ).group_by(SyncTask.status).all()

        status_dict = {s: c for s, c in status_counts}

        # Last execution status counts
        last_status_counts = self.db.query(
            SyncTask.last_status,
            func.count(SyncTask.id)
        ).filter(
            SyncTask.last_status.isnot(None)
        ).group_by(SyncTask.last_status).all()

        last_status_dict = {s: c for s, c in last_status_counts}

        return {
            "total": total or 0,
            "active": status_dict.get("active", 0),
            "queued": last_status_dict.get("queued", 0),
            "paused": status_dict.get("paused", 0),
            "completed": status_dict.get("completed", 0),
            "success": last_status_dict.get("success", 0),
            "failed": last_status_dict.get("failed", 0),
            "running": last_status_dict.get("running", 0),
        }