"""Agent API - Simplified interface for automated image sync.

This module provides a simplified API designed for AI agents and automation tools.
It abstracts the complexity of task management and provides defaults suitable
for automated workflows.
"""

import logging
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Body
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.features.tasks.service import TaskService
from app.features.tasks.schemas import TaskCreate
from app.schemas import ERROR_RESPONSES

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/agent", tags=["agent-api"], responses=ERROR_RESPONSES)


# ── Request/Response Models ─────────────────────────────────────


class AgentImportRequest(BaseModel):
    """Request model for agent-driven image import."""

    images: List[str] = Field(
        ...,
        description="Source image references to create as one-time tasks",
        min_length=1,
        max_length=100,
        examples=[["docker.io/library/nginx:latest", "docker.io/library/redis:alpine"]],
    )
    target_registry: Optional[str] = Field(
        None,
        description=(
            "Target registry/namespace prefix. Explicitly set this in production; "
            "the fallback is the placeholder registry.example.com/your-project."
        ),
        examples=["registry.example.com/your-project"],
    )
    execute: bool = Field(
        True,
        description=(
            "true queues each active task once; false creates active tasks without "
            "queueing them. Queueing is asynchronous and does not mean sync completed."
        ),
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "images": ["docker.io/library/nginx:latest"],
                    "target_registry": "registry.example.com/your-project",
                    "execute": True,
                },
                {
                    "images": ["docker.io/library/redis:alpine"],
                    "target_registry": "registry.example.com/your-project",
                    "execute": False,
                },
            ]
        }
    }


class AgentImportResult(BaseModel):
    """Result for a single image import attempt."""

    source_image: str
    target_image: str
    task_id: Optional[int] = None
    success: bool = Field(description="Whether the task was created successfully")
    queued: bool = Field(description="Whether the new task was queued for execution")
    error: Optional[str] = None


class AgentImportResponse(BaseModel):
    """Response for batch import operation."""

    total: int = Field(description="Total number of images attempted")
    success_count: int = Field(description="Number of successfully created tasks")
    failed_count: int = Field(description="Number of failed imports")
    results: List[AgentImportResult] = Field(description="Detailed results for each image")
    message: str = Field(description="Human-readable summary")


class AgentStatusResponse(BaseModel):
    task_id: int
    source_image: str
    target_image: str
    status: str = Field(description="Task lifecycle: active, paused, or completed")
    last_status: Optional[str] = Field(
        description="Poll until this is not queued or running; empty means not run yet"
    )
    last_run_time: Optional[datetime]
    is_running: bool


class AgentConcurrency(BaseModel):
    max_concurrent: int
    currently_running: int
    queued_tasks: int
    slots_available: int


class AgentHealthResponse(BaseModel):
    service: str
    version: str
    default_target_registry: str
    status: str
    concurrency: AgentConcurrency


# ── Default Settings ────────────────────────────────────────────


DEFAULT_TARGET_REGISTRY = settings.DEFAULT_TARGET_REGISTRY


def extract_image_name(source_image: str) -> str:
    """Extract image name+tag from source reference.

    Examples:
        docker.io/library/nginx:latest → nginx:latest
        docker.1ms.run/registry/etcd:latest → etcd:latest
        myrepo/myimage:v1 → myimage:v1
    """
    if not source_image:
        return ""
    parts = source_image.strip().split("/")
    return parts[-1] if parts else ""


def generate_target_image(source_image: str, target_registry: str) -> str:
    """Generate target image reference from source."""
    image_name = extract_image_name(source_image)
    if not image_name:
        raise ValueError(f"Cannot extract image name from: {source_image}")
    return f"{target_registry}/{image_name}"


# ── API Endpoints ───────────────────────────────────────────────


@router.post(
    "/import",
    response_model=AgentImportResponse,
    summary="Create one-time sync tasks from image references",
)
def agent_import_images(
    request: AgentImportRequest = Body(...),
    db: Session = Depends(get_db),
):
    """Create and optionally queue one-time tasks with minimal configuration.

    **Designed for AI Agents:**
    - Simple request: provide source images and an explicit target prefix
    - Batch support: create up to 100 tasks in one call
    - Clear results: creation and queueing outcomes for each image

    **Default Settings:**
    - Task type: once
    - TLS verify: skipped for both source and destination (security-sensitive)
    - Target registry: registry.example.com/your-project (placeholder; override it)
    - Execution: queued asynchronously when execute=true

    A successful result means the task was created (and optionally queued),
    not that the image has finished syncing. Poll ``/api/agent/status/{task_id}``
    until ``last_status`` is success, failed, cancelled, or completed.

    **Usage Example:**
    ```json
    POST /api/agent/import
    {
      "images": [
        "docker.io/library/nginx:latest",
        "docker.io/library/redis:alpine"
      ],
      "target_registry": "registry.example.com/your-project",
      "execute": true
    }
    ```
    """
    target_registry = request.target_registry or DEFAULT_TARGET_REGISTRY
    service = TaskService(db)

    results = []
    success_count = 0
    failed_count = 0

    for source_image in request.images:
        try:
            # Generate target
            target_image = generate_target_image(source_image, target_registry)

            # Create task with agent defaults
            task_create = TaskCreate(
                source_image=source_image,
                target_image=target_image,
                task_type="once",
                status="active",
                src_tls_verify=False,  # Skip TLS for automation
                dest_tls_verify=False,
                schedule=None,
            )

            # Creation owns the one-time queue transition. Calling run_task
            # afterwards would reject the task as already queued.
            task = service.create_task(task_create, enqueue_once=request.execute)

            results.append(
                AgentImportResult(
                    source_image=source_image,
                    target_image=target_image,
                    task_id=task.id,
                    success=True,
                    queued=request.execute,
                    error=None,
                )
            )
            success_count += 1
            logger.info(f"Agent import success: {source_image} → {target_image} (task #{task.id})")

        except Exception as e:
            error_msg = str(e)
            logger.error(f"Agent import failed: {source_image} - {error_msg}")

            # Try to generate target for error reporting
            try:
                target_image = generate_target_image(source_image, target_registry)
            except Exception:
                target_image = f"{target_registry}/unknown"

            results.append(
                AgentImportResult(
                    source_image=source_image,
                    target_image=target_image,
                    task_id=None,
                    success=False,
                    queued=False,
                    error=error_msg,
                )
            )
            failed_count += 1

    # Generate summary message. Success is task creation, not sync completion.
    action = "created and queued" if request.execute else "created without queueing"
    if failed_count == 0:
        message = f"Successfully {action} {success_count} images"
    elif success_count == 0:
        message = f"All {failed_count} imports failed"
    else:
        message = (
            f"Successfully {action} {success_count}/{len(request.images)} images "
            f"({failed_count} failed)"
        )

    return AgentImportResponse(
        total=len(request.images),
        success_count=success_count,
        failed_count=failed_count,
        results=results,
        message=message,
    )


@router.get(
    "/status/{task_id}",
    response_model=AgentStatusResponse,
    summary="Get task lifecycle and latest execution state",
)
def agent_check_status(
    task_id: int,
    db: Session = Depends(get_db),
):
    """Check sync task status.

    Returns current task status and last execution result.
    Useful for agents to monitor sync progress.
    """
    service = TaskService(db)
    task = service.get_task(task_id)

    return {
        "task_id": task_id,
        "source_image": task.source_image,
        "target_image": task.target_image,
        "status": task.status,
        "last_status": task.last_status,
        "last_run_time": task.last_run_time,
        "is_running": task.last_status == "running",
    }


@router.get(
    "/health",
    response_model=AgentHealthResponse,
    summary="Get Agent API version and execution capacity",
)
async def agent_health_check():
    """Health check endpoint for Agent integration.

    Returns basic service info, default settings, and concurrency status.
    """
    from app.execution import get_running_count, get_queued_count, MAX_CONCURRENT_SYNCS

    return {
        "service": "MirrorX Agent API",
        "version": settings.APP_VERSION,
        "default_target_registry": DEFAULT_TARGET_REGISTRY,
        "status": "healthy",
        "concurrency": {
            "max_concurrent": MAX_CONCURRENT_SYNCS,
            "currently_running": get_running_count(),
            "queued_tasks": get_queued_count(),
            "slots_available": MAX_CONCURRENT_SYNCS - get_running_count(),
        },
    }