"""Tests for task cancellation, queue interaction and deletion of in-flight tasks."""

import asyncio
import time

import pytest
from unittest.mock import patch

from app.execution import _active_executions, get_active_task


async def _hang_forever(*args, **kwargs):
    """Mock sync_image that blocks until the task is cancelled."""
    await asyncio.sleep(3600)


@pytest.fixture
def fast_poll():
    """Speed up the queue runner poll loop for tests that await dispatch."""
    with patch("app.queue_runner.POLL_INTERVAL", 0.05):
        yield


@pytest.fixture
def hanging_sync():
    """Replace app.execution.sync_image (the binding execute_sync uses) with one that hangs."""
    with patch("app.execution.sync_image", new=_hang_forever):
        yield


def wait_for_task_status(client, task_id, status, timeout=5.0):
    """Poll the API until a task reaches the given last_status."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = client.get(f"/api/tasks/{task_id}").json()
        if data.get("last_status") == status:
            return data
        time.sleep(0.05)
    raise AssertionError(f"task {task_id} did not reach last_status={status!r}")


def create_once_task(client):
    """Create a one-time task, which starts queued."""
    resp = client.post("/api/tasks", json={
        "source_image": "docker.io/library/nginx:latest",
        "target_image": "registry.example.com/your-project/nginx:latest",
        "task_type": "once",
        "status": "active",
    })
    assert resp.status_code == 201
    return resp.json()


class TestCancelQueuedTask:
    """Cancelling a task that is waiting in the queue."""

    def test_cancel_queued_once_task(self, fast_poll, client):
        task = create_once_task(client)
        assert task["last_status"] == "queued"

        resp = client.post(f"/api/tasks/{task['id']}/cancel")
        assert resp.status_code == 200

        data = client.get(f"/api/tasks/{task['id']}").json()
        assert data["last_status"] == "cancelled"

        # Give the queue runner several poll cycles - it must not dispatch
        # a cancelled task.
        time.sleep(0.4)
        data = client.get(f"/api/tasks/{task['id']}").json()
        assert data["last_status"] == "cancelled"

    def test_cancelled_task_can_run_again(self, fast_poll, client, hanging_sync):
        task = create_once_task(client)
        client.post(f"/api/tasks/{task['id']}/cancel")

        resp = client.post(f"/api/tasks/{task['id']}/run")
        assert resp.status_code == 200

        # It is queued again and the runner dispatches it.
        data = wait_for_task_status(client, task["id"], "running")
        assert data["last_status"] == "running"


class TestCancelRunningTask:
    """Cancelling a task that is actively syncing."""

    def test_cancel_running_task(self, fast_poll, client, hanging_sync):
        task = create_once_task(client)
        wait_for_task_status(client, task["id"], "running")

        resp = client.post(f"/api/tasks/{task['id']}/cancel")
        assert resp.status_code == 200

        data = wait_for_task_status(client, task["id"], "cancelled")
        assert data["last_status"] == "cancelled"
        # Execution registry must be cleaned up.
        assert get_active_task(task["id"]) is None

    def test_cancel_not_running_or_queued(self, client, sample_task_payload):
        # A scheduled task that has never run: nothing to cancel.
        task = client.post("/api/tasks", json=sample_task_payload).json()
        assert task["last_status"] in ("", None)

        resp = client.post(f"/api/tasks/{task['id']}/cancel")
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "TASK_CANNOT_RUN"

    def test_cancel_not_found(self, client):
        resp = client.post("/api/tasks/999/cancel")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "TASK_NOT_FOUND"


class TestPauseWhileQueued:
    """Pausing a queued task must remove it from the queue."""

    def test_pause_queued_task_clears_queue_marker(self, fast_poll, client):
        task = create_once_task(client)
        assert task["last_status"] == "queued"

        resp = client.post(f"/api/tasks/{task['id']}/pause")
        assert resp.status_code == 200

        data = client.get(f"/api/tasks/{task['id']}").json()
        assert data["status"] == "paused"
        assert data["last_status"] in ("", None)

        # Runner must never dispatch it even though it was previously queued.
        time.sleep(0.4)
        data = client.get(f"/api/tasks/{task['id']}").json()
        assert data["last_status"] in ("", None)


class TestDeleteInFlightTask:
    """Deleting a queued/running task must actually stop it."""

    def test_delete_queued_task(self, fast_poll, client):
        task = create_once_task(client)
        assert task["last_status"] == "queued"

        resp = client.delete(f"/api/tasks/{task['id']}")
        assert resp.status_code == 200

        assert client.get(f"/api/tasks/{task['id']}").status_code == 404
        time.sleep(0.4)
        assert client.get(f"/api/tasks/{task['id']}").status_code == 404

    def test_delete_running_task_cancels_execution(self, fast_poll, client, hanging_sync):
        task = create_once_task(client)
        wait_for_task_status(client, task["id"], "running")

        resp = client.delete(f"/api/tasks/{task['id']}")
        assert resp.status_code == 200

        assert client.get(f"/api/tasks/{task['id']}").status_code == 404
        # The background execution must have been cancelled, not left running.
        assert get_active_task(task["id"]) is None
        assert task["id"] not in _active_executions


class TestSchedulerEnqueues:
    """Cron-fired tasks must be enqueued, not executed directly."""

    def test_wrapper_queues_task(self, client, sample_task_payload):
        task = client.post("/api/tasks", json=sample_task_payload).json()

        from app.scheduler import _sync_and_log_wrapper
        _sync_and_log_wrapper(task["id"])

        data = client.get(f"/api/tasks/{task['id']}").json()
        assert data["last_status"] == "queued"

    def test_wrapper_skips_inactive(self, client, sample_task_payload):
        payload = {**sample_task_payload, "status": "paused"}
        task = client.post("/api/tasks", json=payload).json()

        from app.scheduler import _sync_and_log_wrapper
        _sync_and_log_wrapper(task["id"])

        data = client.get(f"/api/tasks/{task['id']}").json()
        assert data["last_status"] in ("", None)

    def test_wrapper_skips_running(self, fast_poll, hanging_sync, client, sample_task_payload):
        # One-time task gets dispatched (hanging), then the wrapper must not
        # re-enqueue it. Reuse an one-time task directly.
        task = create_once_task(client)
        wait_for_task_status(client, task["id"], "running")

        from app.scheduler import _sync_and_log_wrapper
        _sync_and_log_wrapper(task["id"])  # no-op for running tasks

        data = client.get(f"/api/tasks/{task['id']}").json()
        assert data["last_status"] == "running"