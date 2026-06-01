"""REST API routes for sync task management.

Controller layer - handles HTTP requests/responses only.
Business logic is delegated to TaskService.
"""

import json
import logging

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.tasks.service import TaskService
from app.features.tasks.schemas import (
    ActionResponse,
    BatchTaskCreate,
    BatchTaskResponse,
    LogResponse,
    PaginatedTasks,
    TaskResponse,
    TaskCreate,
    TaskUpdate,
)
from app.scheduler import get_cron_description, _validate_cron
from app.execution import get_stream_buffer, _stream_buffers, _stream_lock

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tasks", tags=["sync-tasks"])


# ── Dependency Injection ───────────────────────────────────────


def get_task_service(db: Session = Depends(get_db)) -> TaskService:
    """Provide TaskService instance with database session."""
    return TaskService(db)


# ── CRUD ──────────────────────────────────────────────────────


@router.get("/stats")
def get_task_stats(service: TaskService = Depends(get_task_service)):
    """Get global task statistics.

    Returns counts for:
    - Total tasks
    - Active, paused, completed tasks
    - Success, failed, running execution status
    - Currently running sync operations (concurrency info)

    This endpoint is separate from paginated list for performance.
    """
    from app.execution import get_running_count, get_running_tasks, MAX_CONCURRENT_SYNCS

    stats = service.get_stats()

    # Add concurrency information
    stats["concurrency"] = {
        "max_concurrent": MAX_CONCURRENT_SYNCS,
        "currently_running": get_running_count(),
        "running_task_ids": get_running_tasks(),
        "slots_available": MAX_CONCURRENT_SYNCS - get_running_count(),
    }

    return stats


@router.post("", response_model=TaskResponse, status_code=201)
def create_task(task: TaskCreate, service: TaskService = Depends(get_task_service)):
    """Create a new sync task and schedule it if status is active."""
    return service.create_task(task)


@router.post("/batch", response_model=BatchTaskResponse, status_code=201)
def batch_create_tasks(
    batch: BatchTaskCreate, service: TaskService = Depends(get_task_service)
):
    """Batch create multiple sync tasks in a single request.

    Creates up to 500 tasks efficiently. Individual validation errors
    are returned without aborting the entire batch.

    **Important**: One-time tasks are NOT executed immediately to prevent
    resource exhaustion. Use the `/api/tasks/batch-run` endpoint to trigger
    execution after creation, which respects concurrency limits (max 3 concurrent).

    Example:
        {
            "tasks": [
                {"source_image": "docker.io/library/nginx:latest", "target_image": "registry.example.com/nginx:latest"},
                {"source_image": "docker.io/library/redis:alpine", "target_image": "registry.example.com/redis:alpine"}
            ]
        }
    """
    result = service.batch_create_tasks(batch.tasks)
    return BatchTaskResponse(**result)


@router.get("", response_model=PaginatedTasks)
def list_tasks(
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(50, ge=1, le=200, description="Max records to return"),
    status: str = Query(None, description="Filter by task status (active/paused/completed)"),
    last_status: str = Query(None, description="Filter by execution result (queued/running/success/failed)"),
    task_type: str = Query(None, description="Filter by task type"),
    search: str = Query(None, description="Search source/target image"),
    service: TaskService = Depends(get_task_service),
):
    """List sync tasks with pagination and optional filtering."""
    items, total = service.list_tasks(skip, limit, status, last_status, task_type, search)
    return PaginatedTasks(items=items, total=total, skip=skip, limit=limit)


@router.get("/{task_id}", response_model=TaskResponse)
def get_task(task_id: int, service: TaskService = Depends(get_task_service)):
    """Get a single sync task by ID."""
    return service.get_task(task_id)


@router.put("/{task_id}", response_model=TaskResponse)
def update_task(
    task_id: int, updates: TaskUpdate, service: TaskService = Depends(get_task_service)
):
    """Update a sync task. Reschedules if schedule or status changes."""
    return service.update_task(task_id, updates)


@router.delete("/{task_id}", response_model=ActionResponse)
def delete_task(task_id: int, service: TaskService = Depends(get_task_service)):
    """Delete a sync task and remove it from the scheduler."""
    service.delete_task(task_id)
    return ActionResponse(message=f"Task {task_id} deleted", task_id=task_id)


# ── Actions ───────────────────────────────────────────────────


@router.post("/{task_id}/run", response_model=ActionResponse)
def run_task(task_id: int, service: TaskService = Depends(get_task_service)):
    """Queue a sync task for execution.

    Sets task status to 'queued'. The queue runner will pick it up
    when a sync slot is available (max 3 concurrent).
    """
    service.run_task(task_id)
    return ActionResponse(message=f"Task {task_id} queued for execution", task_id=task_id)


@router.post("/{task_id}/pause", response_model=ActionResponse)
def pause_task(task_id: int, service: TaskService = Depends(get_task_service)):
    """Pause a sync task (remove from scheduler, keep in DB)."""
    service.pause_task(task_id)
    return ActionResponse(message=f"Task {task_id} paused", task_id=task_id)


@router.post("/{task_id}/resume", response_model=ActionResponse)
def resume_task(task_id: int, service: TaskService = Depends(get_task_service)):
    """Resume a paused sync task (re-add to scheduler)."""
    service.resume_task(task_id)
    return ActionResponse(message=f"Task {task_id} resumed", task_id=task_id)


# ── Batch ─────────────────────────────────────────────────────


@router.post("/batch-run", response_model=ActionResponse)
def batch_run_tasks(service: TaskService = Depends(get_task_service)):
    """Queue all active tasks for execution.

    Sets all active tasks to 'queued' status. The queue runner
    picks them up one by one, respecting the 3-slot concurrency limit.
    No limit on batch size - just DB status updates.
    """
    count = service.batch_run_tasks()
    return ActionResponse(message=f"Queued {count} tasks for execution", task_id=None)


# ── Logs ──────────────────────────────────────────────────────


@router.get("/{task_id}/logs/stream")
async def stream_logs(task_id: int, service: TaskService = Depends(get_task_service)):
    """Server-Sent Events: stream real-time sync output for a task.

    Sends SSE events with each line of skopeo output while the task is running.
    Clients receive `{"line": "...", "task_id": N}` events.
    Stream ends with a `done` event when the buffer is cleared.

    If task is not currently running, waits up to 30 seconds for it to start.
    """
    # Validate task exists
    service.get_task(task_id)

    async def event_stream():
        import asyncio

        # Wait for buffer to appear (task may not have started yet)
        buf = None
        wait_count = 0
        while buf is None and wait_count < 100:  # 30 seconds max
            buf = get_stream_buffer(task_id)
            if buf is None:
                await asyncio.sleep(0.3)
                wait_count += 1

        # If still no buffer after waiting, task is not running
        if buf is None:
            yield f"data: {json.dumps({'done': True, 'task_id': task_id})}\n\n"
            return

        logger.info("SSE connected for task %d, buffer found with %d lines", task_id, len(buf))
        last_idx = 0
        no_new_data_count = 0

        while True:
            # Send any new lines in the buffer
            with _stream_lock:
                if task_id not in _stream_buffers:
                    # Buffer was cleared, task completed
                    # Send remaining lines first
                    current_len = len(buf)
                    for i in range(last_idx, current_len):
                        data = json.dumps({"line": buf[i], "task_id": task_id})
                        yield f"data: {data}\n\n"
                    yield f"data: {json.dumps({'done': True, 'task_id': task_id})}\n\n"
                    logger.info("SSE stream done for task %d (buffer cleared)", task_id)
                    break

                current_len = len(buf)
                if current_len > last_idx:
                    new_lines = current_len - last_idx
                    for i in range(last_idx, current_len):
                        data = json.dumps({"line": buf[i], "task_id": task_id})
                        yield f"data: {data}\n\n"
                    logger.debug("SSE sent %d lines for task %d", new_lines, task_id)
                    last_idx = current_len
                    no_new_data_count = 0
                else:
                    no_new_data_count += 1
                    # If no new data for 60 iterations (18 seconds), check if task still running
                    if no_new_data_count > 60:
                        # Check task status in database
                        from app.database import SessionLocal
                        from app.models import SyncTask
                        db = SessionLocal()
                        try:
                            task = db.get(SyncTask, task_id)
                            if task and task.last_status != "running":
                                yield f"data: {json.dumps({'done': True, 'task_id': task_id})}\n\n"
                                logger.info("SSE stream done for task %d (task not running)", task_id)
                                break
                        finally:
                            db.close()
                        no_new_data_count = 0

            await asyncio.sleep(0.3)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/{task_id}/logs", response_model=list[LogResponse])
def get_task_logs(
    task_id: int,
    limit: int = Query(50, ge=1, le=500, description="Maximum number of log entries"),
    service: TaskService = Depends(get_task_service),
):
    """Get execution logs for a task, newest first."""
    # Validate task exists
    service.get_task(task_id)
    return service.repo.list_logs(task_id, limit)


# ── Cron description ──────────────────────────────────────────


@router.get("/cron/describe")
def describe_cron(expr: str = Query(..., min_length=1, description="Cron expression")):
    """Return a human-readable description of a cron expression."""
    if not _validate_cron(expr):
        from app.core.errors import InvalidCronError
        raise InvalidCronError(expr)
    return {"expression": expr, "description": get_cron_description(expr)}