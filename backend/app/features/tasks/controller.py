"""REST API routes for sync task management.

Controller layer - handles HTTP requests/responses only.
Business logic is delegated to TaskService.
"""

import json
import logging
from typing import Union

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.tasks.service import TaskService
from app.features.tasks.schemas import (
    ActionResponse,
    BatchActionRequest,
    BatchActionResponse,
    BatchActionResult,
    BatchTaskCreate,
    BatchTaskResponse,
    ChildrenStats,
    CronDescriptionResponse,
    LogResponse,
    PaginatedTasks,
    StatsResponse,
    SyncProgress,
    TaskResponse,
    TaskCreate,
    TaskUpdate,
)
from app.scheduler import get_cron_description, _validate_cron
from app.execution import get_stream_buffer, get_sync_progress, _stream_buffers, _stream_lock
from app.schemas import ERROR_RESPONSES

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tasks", tags=["sync-tasks"], responses=ERROR_RESPONSES)


def _attach_sync_progress(response: TaskResponse) -> TaskResponse:
    """Attach best-effort layer progress to running tasks (pure memory read)."""
    if response.last_status == "running":
        progress = get_sync_progress(response.id)
        if progress:
            response.sync_progress = SyncProgress(**progress)
    return response


# ── Dependency Injection ───────────────────────────────────────


def get_task_service(db: Session = Depends(get_db)) -> TaskService:
    """Provide TaskService instance with database session."""
    return TaskService(db)


# ── CRUD ──────────────────────────────────────────────────────


@router.get("/stats", response_model=StatsResponse, summary="Get task counts and execution capacity")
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
    from app.netstats import sample_network_rate

    stats = service.get_stats()

    # Add concurrency information
    stats["concurrency"] = {
        "max_concurrent": MAX_CONCURRENT_SYNCS,
        "currently_running": get_running_count(),
        "running_task_ids": get_running_tasks(),
        "slots_available": MAX_CONCURRENT_SYNCS - get_running_count(),
    }

    # NIC-style network throughput (real bytes/s; None on non-Linux)
    rx_bps, tx_bps = sample_network_rate()
    stats["network"] = {"rx_bps": rx_bps, "tx_bps": tx_bps}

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
    limit: int = Query(50, ge=1, le=1000, description="Max records to return"),
    status: str = Query(None, description="Filter by task status (active/paused/completed)"),
    last_status: str = Query(None, description="Filter by execution result (queued/running/success/failed)"),
    task_type: str = Query(None, description="Filter by task type"),
    search: str = Query(None, description="Search source/target image"),
    parent_id: int = Query(None, description="Filter child tasks of a repo task by its id"),
    service: TaskService = Depends(get_task_service),
):
    """List sync tasks with pagination and optional filtering."""
    items, total = service.list_tasks(skip, limit, status, last_status, task_type, search, parent_id)
    # Aggregate children progress for repo parent rows (single grouped query)
    repo_parent_ids = [t.id for t in items if t.task_type == "repo" and t.parent_id is None]
    children_map = service.repo.get_children_counts(repo_parent_ids) if repo_parent_ids else {}
    responses = []
    for t in items:
        resp = TaskResponse.model_validate(t)
        if t.id in children_map:
            resp.children_stats = ChildrenStats(**children_map[t.id])
        responses.append(_attach_sync_progress(resp))
    return PaginatedTasks(items=responses, total=total, skip=skip, limit=limit)


@router.get("/{task_id}", response_model=TaskResponse)
def get_task(task_id: int, service: TaskService = Depends(get_task_service)):
    """Get a single sync task by ID."""
    task = service.get_task(task_id)
    resp = TaskResponse.model_validate(task)
    # Repo parents also carry child progress so the children view (parent_id filter)
    # can show per-parent stats instead of the global ones.
    if task.task_type == "repo" and task.parent_id is None:
        children_map = service.repo.get_children_counts([task.id])
        if task.id in children_map:
            resp.children_stats = ChildrenStats(**children_map[task.id])
    return _attach_sync_progress(resp)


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
def run_task(
    task_id: int,
    force_full: bool = Query(False, description="Repo tasks: skip target diff and re-sync all tags"),
    service: TaskService = Depends(get_task_service),
):
    """Queue a sync task for execution.

    Sets task status to 'queued'. The queue runner will pick it up
    when a sync slot is available (max 3 concurrent). For repo tasks,
    force_full re-syncs every tag even if it already exists on target.
    """
    service.run_task(task_id, force_full=force_full)
    return ActionResponse(message=f"Task {task_id} queued for execution", task_id=task_id)


@router.post("/batch-delete", response_model=BatchActionResponse)
def batch_delete_tasks(
    batch: BatchActionRequest, service: TaskService = Depends(get_task_service)
):
    """Delete multiple tasks. Repo parents cascade to their children."""
    result = service.batch_delete(batch.ids)
    return BatchActionResponse(
        total=result["total"], succeeded=result["succeeded"],
        failed=result["failed"],
        results=[BatchActionResult(**r) for r in result["results"]],
    )


@router.post("/batch-cancel", response_model=BatchActionResponse)
async def batch_cancel_tasks(
    batch: BatchActionRequest, service: TaskService = Depends(get_task_service)
):
    """Cancel multiple queued/running tasks."""
    result = await service.batch_cancel(batch.ids)
    return BatchActionResponse(
        total=result["total"], succeeded=result["succeeded"],
        failed=result["failed"],
        results=[BatchActionResult(**r) for r in result["results"]],
    )


@router.post("/{task_id}/children/cancel", response_model=ActionResponse)
def cancel_all_children(task_id: int, service: TaskService = Depends(get_task_service)):
    """Cancel all queued/running children of a repo task (keep history)."""
    count = service.cancel_all_children(task_id)
    return ActionResponse(message=f"Cancelled {count} queued child tasks of task {task_id}", task_id=task_id)


@router.post("/{task_id}/children/delete", response_model=ActionResponse)
def delete_all_children(task_id: int, service: TaskService = Depends(get_task_service)):
    """Delete all children of a repo task (keep the parent)."""
    count = service.delete_all_children(task_id)
    return ActionResponse(message=f"Deleted {count} child tasks of task {task_id}", task_id=task_id)


@router.post("/{task_id}/cancel", response_model=ActionResponse)
async def cancel_task(task_id: int, service: TaskService = Depends(get_task_service)):
    """Cancel a queued or running task.

    Queued tasks are unqueued immediately. Running tasks have their
    background execution cancelled (the skopeo subprocess is killed) and
    the task is marked 'cancelled'. Cancelled tasks can be run again.
    """
    message = await service.cancel_task(task_id)
    return ActionResponse(message=f"Task {task_id} {message}", task_id=task_id)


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


@router.post(
    "/batch-run",
    response_model=Union[ActionResponse, BatchActionResponse],
    summary="Queue tasks for execution (all eligible, or selected ids)",
)
def batch_run_tasks(
    batch: BatchActionRequest | None = None,
    service: TaskService = Depends(get_task_service),
):
    """Queue tasks for execution.

    Without a request body: queues all eligible active tasks (skips already
    queued/running tasks and succeeded one-time tasks).

    With ``{"ids": [...]}``: queues exactly the selected tasks and returns
    per-item results, matching batch-delete/batch-cancel semantics.
    """
    result = service.batch_run_tasks(batch.ids if batch is not None else None)
    if batch is None:
        return ActionResponse(
            message=f"Queued {result['succeeded']} tasks for execution",
            task_id=None,
        )
    return BatchActionResponse(
        total=result["total"],
        succeeded=result["succeeded"],
        failed=result["failed"],
        results=[BatchActionResult(**r) for r in result["results"]],
    )


# ── Logs ──────────────────────────────────────────────────────


def _task_exists_and_not_running(task_id: int) -> bool:
    """Check whether the task exists in the DB and is no longer running.

    Called from the SSE generator OUTSIDE the stream lock: the DB query must
    never run while holding _stream_lock, because execution._output_cb also
    acquires that lock from the event loop - a slow query under the lock
    would stall every running sync's output callback (and with it the whole
    event loop, including /health).
    """
    from app.database import SessionLocal
    from app.models import SyncTask

    db = SessionLocal()
    try:
        task = db.get(SyncTask, task_id)
        return bool(task) and task.last_status != "running"
    finally:
        db.close()


@router.get(
    "/{task_id}/logs/stream",
    responses={
        200: {
            "description": "SSE stream of output lines followed by a done event",
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                    "example": 'data: {"line":"Copying blob sha256:…","task_id":1}\n\n'
                               'data: {"done":true,"task_id":1}\n\n',
                }
            },
        }
    },
)
async def stream_logs(task_id: int, service: TaskService = Depends(get_task_service)):
    """Server-Sent Events: stream real-time sync output for a task.

    Sends SSE events with each line of skopeo output while the task is running.
    Clients receive `{"line": "...", "task_id": N}` events.
    Stream ends with a `done` event when the buffer is cleared.

    If task is not currently running, waits up to 30 seconds for it to start.

    Lock discipline: _stream_lock is a threading.Lock also taken by
    execution._output_cb on the event loop. This generator therefore only
    *snapshots* data under the lock (copy new lines, check buffer existence);
    JSON serialization, `yield` and DB polling all happen outside the lock.
    Holding the lock across a `yield` would block the output callback for as
    long as a slow SSE client applies backpressure on send(), stalling the
    entire event loop.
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
            # ── Snapshot under the lock: no yield / await / DB here ──
            with _stream_lock:
                buffer_alive = task_id in _stream_buffers
                pending_lines = [buf[i] for i in range(last_idx, len(buf))]

            # ── Serialize and send OUTSIDE the lock (yield points) ──
            # get_sync_progress is a tiny in-memory read under its own lock;
            # progress rides on the last pending line so the UI tracks layer
            # starts without a separate polling endpoint.
            progress = get_sync_progress(task_id)
            for index, line in enumerate(pending_lines):
                event: dict = {"line": line, "task_id": task_id}
                if progress is not None and index == len(pending_lines) - 1:
                    event["progress"] = progress
                data = json.dumps(event)
                yield f"data: {data}\n\n"
            if pending_lines:
                logger.debug("SSE sent %d lines for task %d", len(pending_lines), task_id)
                last_idx += len(pending_lines)
                no_new_data_count = 0
            else:
                no_new_data_count += 1

            if not buffer_alive:
                # Buffer was cleared, task completed.
                # Remaining lines were already sent from the snapshot above.
                yield f"data: {json.dumps({'done': True, 'task_id': task_id})}\n\n"
                logger.info("SSE stream done for task %d (buffer cleared)", task_id)
                break

            # If no new data for 60 iterations (18 seconds), check if task
            # still running — DB access stays outside the lock.
            if no_new_data_count > 60:
                no_new_data_count = 0
                if _task_exists_and_not_running(task_id):
                    yield f"data: {json.dumps({'done': True, 'task_id': task_id})}\n\n"
                    logger.info("SSE stream done for task %d (task not running)", task_id)
                    break

            await asyncio.sleep(0.3)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            # Disable intermediary buffering (nginx/ingress) so SSE events
            # reach the client immediately instead of being buffered.
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache",
        },
    )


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


@router.get("/cron/describe", response_model=CronDescriptionResponse)
def describe_cron(expr: str = Query(..., min_length=1, description="Five-field cron expression in Asia/Shanghai time")):
    """Return a human-readable description of a cron expression."""
    if not _validate_cron(expr):
        from app.core.errors import InvalidCronError
        raise InvalidCronError(expr)
    return {"expression": expr, "description": get_cron_description(expr)}