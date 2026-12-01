"""Pydantic schemas for task request/response validation."""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_serializer

# ── Enums ──────────────────────────────────────────────────────

class TaskStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


class TaskType(str, Enum):
    SCHEDULED = "scheduled"
    ONCE = "once"
    REPO = "repo"


class LogStatus(str, Enum):
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


# ── Task Schemas ──────────────────────────────────────────────

class ChildrenStats(BaseModel):
    """Aggregated child task counts for a repo-sync parent."""
    queued: int = 0
    running: int = 0
    success: int = 0
    failed: int = 0
    cancelled: int = 0
    total: int = 0


class TaskCreate(BaseModel):
    """Schema for creating a new sync task."""
    source_image: Optional[str] = Field(None, min_length=1, description="Source image reference")
    target_image: Optional[str] = Field(None, min_length=1, description="Target image reference")
    schedule: Optional[str] = Field("", description="Cron expression (empty for one-time tasks)")
    task_type: Optional[TaskType] = Field(TaskType.SCHEDULED)
    status: Optional[TaskStatus] = Field(TaskStatus.ACTIVE)
    src_tls_verify: Optional[bool] = Field(True, description="Verify TLS for source registry")
    dest_tls_verify: Optional[bool] = Field(True, description="Verify TLS for target registry")
    # Repo-sync fields (required when task_type='repo')
    source_repo: Optional[str] = Field(None, description="Source repo, e.g. quay.io/ascend or quay.io/ascend/vllm-ascend")
    target_repo: Optional[str] = Field(None, description="Target repo prefix, e.g. registry.example.com/ascend")
    repo_scope: Optional[str] = Field(None, description="image (all tags of one image) or namespace (all repos under it)")
    tag_filter: Optional[str] = Field(None, description="Optional regex to filter tags")


class TaskUpdate(BaseModel):
    """Schema for updating an existing sync task."""
    source_image: Optional[str] = Field(None, min_length=1)
    target_image: Optional[str] = Field(None, min_length=1)
    schedule: Optional[str] = Field(None)
    task_type: Optional[TaskType] = Field(None)
    status: Optional[TaskStatus] = Field(None)
    src_tls_verify: Optional[bool] = None
    dest_tls_verify: Optional[bool] = None
    source_repo: Optional[str] = Field(None)
    target_repo: Optional[str] = Field(None)
    repo_scope: Optional[str] = Field(None)
    tag_filter: Optional[str] = Field(None)


class TaskResponse(BaseModel):
    """Schema returned for task queries."""
    id: int
    source_image: str = ""
    target_image: str = ""
    schedule: Optional[str] = ""
    task_type: str = "scheduled"
    status: str
    src_tls_verify: bool = True
    dest_tls_verify: bool = True
    last_run_time: Optional[datetime] = None
    last_status: Optional[str] = ""
    source_repo: Optional[str] = None
    target_repo: Optional[str] = None
    repo_scope: Optional[str] = None
    tag_filter: Optional[str] = None
    parent_id: Optional[int] = None
    children_stats: Optional[ChildrenStats] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @field_serializer("last_run_time", "created_at", "updated_at")
    def _serialize_utc(self, v):
        if v is None:
            return None
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.isoformat()


# ── Log Schemas ───────────────────────────────────────────────

class LogResponse(BaseModel):
    """Schema returned for log queries."""
    id: int
    task_id: int
    started_at: datetime
    finished_at: Optional[datetime] = None
    status: str
    output: Optional[str] = ""
    error: Optional[str] = ""

    model_config = {"from_attributes": True}

    @field_serializer("started_at", "finished_at")
    def _serialize_utc(self, v):
        if v is None:
            return None
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.isoformat()


# ── Action Response ───────────────────────────────────────────

class ActionResponse(BaseModel):
    """Generic response for action endpoints."""
    message: str
    task_id: Optional[int] = None
    log_id: Optional[int] = None


# ── Batch Schemas ───────────────────────────────────────────────

class BatchTaskCreate(BaseModel):
    """Schema for batch creating multiple sync tasks."""
    tasks: list[TaskCreate] = Field(..., min_length=1, description="List of tasks to create")


class BatchTaskResponse(BaseModel):
    """Schema returned for batch task creation."""
    created: list[TaskResponse]
    failed: list[dict]  # [{index, error, task_data}]
    total_requested: int
    total_created: int
    total_failed: int


class BatchActionRequest(BaseModel):
    """Schema for batch actions (delete/cancel) on multiple tasks."""
    ids: list[int] = Field(..., min_length=1, max_length=500, description="Task IDs to act on")


class BatchActionResult(BaseModel):
    id: int
    success: bool
    error: Optional[str] = None


class BatchActionResponse(BaseModel):
    """Schema returned for batch action operations."""
    total: int
    succeeded: int
    failed: int
    results: list[BatchActionResult]


# ── Pagination ────────────────────────────────────────────────

class PaginatedTasks(BaseModel):
    """Paginated task list response."""
    items: list[TaskResponse]
    total: int
    skip: int
    limit: int