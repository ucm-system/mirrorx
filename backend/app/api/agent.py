"""Agent API - Simplified interface for automated image sync.

This module provides a simplified API designed for AI agents and automation tools.
It abstracts the complexity of task management and provides defaults suitable
for automated workflows.
"""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Body
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.tasks.service import TaskService
from app.features.tasks.schemas import TaskCreate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/agent", tags=["agent-api"])


# ── Request/Response Models ─────────────────────────────────────


class AgentImportRequest(BaseModel):
    """Request model for agent-driven image import.

    Designed for simplicity - agents only need to provide source images.
    All other settings have sensible defaults.
    """

    images: List[str] = Field(
        ...,
        description="List of source image references to sync",
        min_length=1,
        examples=["docker.io/library/nginx:latest", "docker.io/library/redis:alpine"]
    )
    target_registry: Optional[str] = Field(
        None,
        description="Target registry base URL (optional, uses default if not provided)",
        examples=["registry.dev.huawei.com/flash_stor"]
    )
    execute: bool = Field(
        True,
        description="Whether to execute sync immediately after creation"
    )


class AgentImportResult(BaseModel):
    """Result for a single image import attempt."""

    source_image: str
    target_image: str
    task_id: Optional[int] = None
    success: bool
    error: Optional[str] = None


class AgentImportResponse(BaseModel):
    """Response for batch import operation."""

    total: int = Field(description="Total number of images attempted")
    success_count: int = Field(description="Number of successfully created tasks")
    failed_count: int = Field(description="Number of failed imports")
    results: List[AgentImportResult] = Field(description="Detailed results for each image")
    message: str = Field(description="Human-readable summary")


# ── Default Settings ────────────────────────────────────────────


DEFAULT_TARGET_REGISTRY = "registry.dev.huawei.com/flash_stor"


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


@router.post("/import", response_model=AgentImportResponse)
async def agent_import_images(
    request: AgentImportRequest = Body(...),
    db: Session = Depends(get_db),
):
    """Import images with minimal configuration.

    **Designed for AI Agents:**
    - Simple request: just provide source images
    - Sensible defaults: single-run tasks, TLS skip, immediate execution
    - Batch support: import multiple images in one call
    - Clear results: detailed success/failure for each image

    **Default Settings:**
    - Task type: once (manual trigger)
    - TLS verify: skipped for both source and destination
    - Target registry: registry.dev.huawei.com/flash_stor (can override)
    - Execution: immediate (can disable with execute=false)

    **Usage Example:**
    ```json
    POST /api/agent/import
    {
      "images": [
        "docker.io/library/nginx:latest",
        "docker.io/library/redis:alpine"
      ],
      "target_registry": "registry.dev.huawei.com/flash_stor",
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

            # Create task
            task = service.create_task(task_create)

            # Execute immediately if requested
            if request.execute:
                service.run_task(task.id)

            results.append(
                AgentImportResult(
                    source_image=source_image,
                    target_image=target_image,
                    task_id=task.id,
                    success=True,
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
            except:
                target_image = f"{target_registry}/unknown"

            results.append(
                AgentImportResult(
                    source_image=source_image,
                    target_image=target_image,
                    task_id=None,
                    success=False,
                    error=error_msg,
                )
            )
            failed_count += 1

    # Generate summary message
    if failed_count == 0:
        message = f"Successfully imported {success_count} images"
    elif success_count == 0:
        message = f"All {failed_count} imports failed"
    else:
        message = f"Imported {success_count}/{request.images.__len__()} images ({failed_count} failed)"

    return AgentImportResponse(
        total=len(request.images),
        success_count=success_count,
        failed_count=failed_count,
        results=results,
        message=message,
    )


@router.get("/status/{task_id}")
async def agent_check_status(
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


@router.get("/health")
async def agent_health_check():
    """Health check endpoint for Agent integration.

    Returns basic service info, default settings, and concurrency status.
    """
    from app.execution import get_running_count, get_queued_count, MAX_CONCURRENT_SYNCS

    return {
        "service": "MirrorX Agent API",
        "version": "1.0",
        "default_target_registry": DEFAULT_TARGET_REGISTRY,
        "status": "healthy",
        "concurrency": {
            "max_concurrent": MAX_CONCURRENT_SYNCS,
            "currently_running": get_running_count(),
            "queued_tasks": get_queued_count(),
            "slots_available": MAX_CONCURRENT_SYNCS - get_running_count(),
        },
    }