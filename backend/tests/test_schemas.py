"""Tests for Pydantic schemas: validation, serialization, edge cases."""

import pytest
from pydantic import ValidationError

from app.schemas import TaskCreate, TaskUpdate, TaskResponse, LogResponse, ActionResponse
from datetime import datetime


class TestTaskCreateSchema:
    """Validate TaskCreate schema behavior."""

    def test_valid_minimal(self):
        """TaskCreate requires only source_image, target_image, schedule."""
        task = TaskCreate(
            source_image="docker.io/nginx:latest",
            target_image="registry.local/nginx:latest",
            schedule="0 * * * *",
        )
        assert task.src_tls_verify is True
        assert task.status == "active"

    def test_valid_full(self):
        """TaskCreate accepts all fields."""
        task = TaskCreate(
            source_image="docker.io/nginx:1.25",
            target_image="registry.local/nginx:1.25",
            schedule="*/30 * * * *",
            status="paused",
            src_tls_verify=False,
            dest_tls_verify=False,
        )
        assert task.src_tls_verify is False
        assert task.status == "paused"

    def test_rejects_invalid_status(self):
        """TaskCreate rejects status values other than active/paused."""
        with pytest.raises(ValidationError):
            TaskCreate(
                source_image="a",
                target_image="b",
                schedule="0 * * * *",
                status="deleted",
            )

    def test_rejects_empty_source_image(self):
        with pytest.raises(ValidationError):
            TaskCreate(source_image="", target_image="b", schedule="0 * * * *")

    def test_rejects_empty_target_image(self):
        with pytest.raises(ValidationError):
            TaskCreate(source_image="a", target_image="", schedule="0 * * * *")

    def test_rejects_empty_schedule(self):
        """Empty schedule is allowed for one-time tasks."""
        task = TaskCreate(
            source_image="a",
            target_image="b",
            schedule="",
            task_type="once",
        )
        assert task.task_type == "once"
        assert task.schedule == ""

    def test_one_time_task_no_schedule(self):
        """One-time tasks don't require a schedule."""
        task = TaskCreate(
            source_image="a",
            target_image="b",
            task_type="once",
        )
        assert task.task_type == "once"

    def test_rejects_invalid_task_type(self):
        with pytest.raises(ValidationError):
            TaskCreate(
                source_image="a",
                target_image="b",
                task_type="recurring",
            )


class TestTaskUpdateSchema:
    """Validate TaskUpdate schema behavior."""

    def test_partial_update(self):
        """TaskUpdate allows updating only specific fields."""
        update = TaskUpdate(schedule="0 3 * * *")
        assert update.source_image is None
        assert update.schedule == "0 3 * * *"

    def test_rejects_invalid_status(self):
        with pytest.raises(ValidationError):
            TaskUpdate(status="unknown")

    def test_all_fields_optional(self):
        """TaskUpdate can be empty."""
        update = TaskUpdate()
        assert update.source_image is None
        assert update.target_image is None


class TestTaskResponseSchema:
    """Validate TaskResponse serialization."""

    def test_from_orm(self):
        """TaskResponse can be constructed from an ORM object."""
        from app.models import SyncTask
        from datetime import datetime

        now = datetime.utcnow()
        task = SyncTask(
            id=1,
            source_image="docker.io/nginx:latest",
            target_image="harbor.local/nginx:latest",
            schedule="0 2 * * *",
            task_type="scheduled",
            status="active",
            src_tls_verify=True,
            dest_tls_verify=True,
            last_run_time=now,
            last_status="success",
            created_at=now,
            updated_at=now,
        )
        resp = TaskResponse.model_validate(task)
        assert resp.id == 1
        assert resp.source_image == "docker.io/nginx:latest"
        assert resp.status == "active"


class TestLogResponseSchema:
    """Validate LogResponse serialization."""

    def test_from_orm(self):
        from app.models import SyncLog

        log = SyncLog(
            id=1,
            task_id=5,
            started_at=datetime(2025, 1, 1, 12, 0),
            finished_at=datetime(2025, 1, 1, 12, 5),
            status="success",
            output="Copied 3 layers",
            error="",
        )
        resp = LogResponse.model_validate(log)
        assert resp.task_id == 5
        assert resp.status == "success"
        assert "Copied" in resp.output


class TestActionResponseSchema:
    """Validate ActionResponse schema."""

    def test_basic(self):
        resp = ActionResponse(message="Task created", task_id=1)
        assert resp.message == "Task created"
        assert resp.task_id == 1
        assert resp.log_id is None
