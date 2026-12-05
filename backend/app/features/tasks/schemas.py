"""Pydantic schemas for task request/response validation."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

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


class SyncProgress(BaseModel):
    """Best-effort layer-based progress for a running sync.

    ``percent`` = started layers / total layers (skopeo's non-TTY output
    reveals layer starts, not byte counts), so it is an estimate and ETA
    values derived from it must be presented as approximate.
    """
    percent: int = Field(ge=0, le=100, description="Byte-weighted progress; capped at 99 until completion")
    layers_total: int
    layers_done: int
    size_bytes: int = Field(description="Sum of layer sizes across the manifests skopeo syncs")
    architectures: list[str] = Field(default_factory=list, description="Source image platforms; from the OCI index when multi-arch")
    rate_bytes_per_sec: Optional[int] = Field(
        default=None,
        description="Sliding-window download-rate estimate in bytes/s; null when unknown",
    )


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

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "source_image": "docker.io/library/nginx:latest",
                    "target_image": "registry.example.com/project/nginx:latest",
                    "task_type": "once",
                    "status": "active",
                    "src_tls_verify": True,
                    "dest_tls_verify": True,
                    "schedule": None,
                },
                {
                    "source_image": "docker.io/library/redis:7-alpine",
                    "target_image": "registry.example.com/project/redis:7-alpine",
                    "task_type": "scheduled",
                    "status": "active",
                    "schedule": "0 2 * * *",
                },
                {
                    "source_repo": "quay.io/ascend/vllm-ascend",
                    "target_repo": "registry.example.com/ascend/vllm-ascend",
                    "task_type": "repo",
                    "repo_scope": "image",
                    "tag_filter": "^v[0-9]+\\.",
                    "status": "active",
                    "schedule": "0 3 * * *",
                },
            ]
        }
    }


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
    task_type: str = Field(default="scheduled", description="once, scheduled, or repo")
    status: str = Field(description="Task lifecycle: active, paused, or completed")
    src_tls_verify: bool = True
    dest_tls_verify: bool = True
    last_run_time: Optional[datetime] = None
    last_status: Optional[str] = Field(
        default="",
        description=(
            "Latest queue/execution state: empty, queued, running, success, "
            "failed, cancelled, or completed. Poll until it is no longer queued/running."
        ),
    )
    source_repo: Optional[str] = None
    target_repo: Optional[str] = None
    repo_scope: Optional[str] = None
    tag_filter: Optional[str] = None
    parent_id: Optional[int] = None
    children_stats: Optional[ChildrenStats] = None
    sync_progress: Optional[SyncProgress] = None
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


class BatchCreateFailure(BaseModel):
    """One rejected item in an otherwise successful batch request."""

    index: int
    error: str
    task_data: dict[str, Any]


class BatchTaskResponse(BaseModel):
    """Schema returned for batch task creation."""
    created: list[TaskResponse]
    failed: list[BatchCreateFailure]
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


class ConcurrencyStats(BaseModel):
    max_concurrent: int
    currently_running: int
    running_task_ids: list[int]
    slots_available: int


class NetworkRate(BaseModel):
    """Deployment-wide NIC throughput (real bytes/s; None when unavailable)."""

    rx_bps: Optional[int] = Field(default=None, description="Receive bytes/s (downloads from sources)")
    tx_bps: Optional[int] = Field(default=None, description="Transmit bytes/s (uploads to targets)")


class StatsResponse(BaseModel):
    """Global counts for top-level tasks and current execution capacity."""

    total: int
    active: int
    queued: int
    paused: int
    completed: int
    success: int
    failed: int
    running: int
    children_total: int
    concurrency: ConcurrencyStats
    network: Optional[NetworkRate] = None


class CronDescriptionResponse(BaseModel):
    expression: str = Field(examples=["0 2 * * *"])
    description: str = Field(examples=["At 02:00 AM"])
