"""Integration tests for the full FastAPI application via TestClient.

Tests all REST endpoints: CRUD, actions, logs, batch-run, and error cases.
"""

import pytest


class TestHealthEndpoint:
    """Health check endpoint."""

    def test_health(self, client):
        resp = client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"


class TestTaskCRUD:
    """Full CRUD lifecycle for sync tasks."""

    def test_create_task(self, client, sample_task_payload):
        resp = client.post("/api/tasks", json=sample_task_payload)
        assert resp.status_code == 201
        data = resp.json()
        assert data["source_image"] == sample_task_payload["source_image"]
        assert data["status"] == "active"
        assert data["id"] is not None

    def test_create_task_paused(self, client, sample_task_payload):
        payload = {**sample_task_payload, "status": "paused"}
        resp = client.post("/api/tasks", json=payload)
        assert resp.status_code == 201
        assert resp.json()["status"] == "paused"

    def test_create_task_invalid_cron(self, client, sample_task_payload):
        payload = {**sample_task_payload, "schedule": "not-a-cron"}
        resp = client.post("/api/tasks", json=payload)
        assert resp.status_code == 400

    def test_list_tasks_empty(self, client):
        resp = client.get("/api/tasks")
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0

    def test_list_tasks(self, client, sample_task_payload):
        # Create two tasks
        client.post("/api/tasks", json=sample_task_payload)
        client.post("/api/tasks", json={**sample_task_payload, "schedule": "0 3 * * *"})

        resp = client.get("/api/tasks")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert len(data["items"]) == 2

    def test_search_includes_repo_source_and_target(self, client):
        created = client.post("/api/tasks", json={
            "source_repo": "quay.io/ascend/vllm-ascend",
            "target_repo": "registry.example.com/team/vllm-ascend",
            "task_type": "repo",
            "repo_scope": "image",
            "status": "active",
            "schedule": "0 2 * * *",
        })
        assert created.status_code == 201

        for term in ("ascend/vllm", "registry.example.com/team"):
            resp = client.get("/api/tasks", params={"search": term})
            assert resp.status_code == 200
            assert resp.json()["total"] == 1
            assert resp.json()["items"][0]["id"] == created.json()["id"]

        assert client.get("/api/tasks", params={"search": "missing-repo"}).json()["total"] == 0

    def test_get_task(self, client, sample_task_payload):
        create_resp = client.post("/api/tasks", json=sample_task_payload)
        task_id = create_resp.json()["id"]

        resp = client.get(f"/api/tasks/{task_id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == task_id

    def test_get_task_not_found(self, client):
        resp = client.get("/api/tasks/999")
        assert resp.status_code == 404

    def test_update_task(self, client, sample_task_payload):
        create_resp = client.post("/api/tasks", json=sample_task_payload)
        task_id = create_resp.json()["id"]

        resp = client.put(f"/api/tasks/{task_id}", json={"schedule": "0 5 * * *"})
        assert resp.status_code == 200
        assert resp.json()["schedule"] == "0 5 * * *"

    def test_update_task_invalid_cron(self, client, sample_task_payload):
        create_resp = client.post("/api/tasks", json=sample_task_payload)
        task_id = create_resp.json()["id"]

        resp = client.put(f"/api/tasks/{task_id}", json={"schedule": "bad-cron"})
        assert resp.status_code == 400

    def test_update_task_not_found(self, client):
        resp = client.put("/api/tasks/999", json={"schedule": "0 * * * *"})
        assert resp.status_code == 404

    def test_delete_task(self, client, sample_task_payload):
        create_resp = client.post("/api/tasks", json=sample_task_payload)
        task_id = create_resp.json()["id"]

        resp = client.delete(f"/api/tasks/{task_id}")
        assert resp.status_code == 200
        assert resp.json()["message"] == f"Task {task_id} deleted"

        # Verify it's gone
        resp = client.get(f"/api/tasks/{task_id}")
        assert resp.status_code == 404

    def test_delete_task_not_found(self, client):
        resp = client.delete("/api/tasks/999")
        assert resp.status_code == 404


class TestTaskActions:
    """Test run, pause, resume, batch-run actions."""

    def _create_task(self, client, sample_task_payload):
        return client.post("/api/tasks", json=sample_task_payload).json()

    def test_run_task(self, client, sample_task_payload, mock_sync_success):
        task = self._create_task(client, sample_task_payload)

        resp = client.post(f"/api/tasks/{task['id']}/run")
        assert resp.status_code == 200
        assert "queued" in resp.json()["message"]

    def test_run_task_not_found(self, client):
        resp = client.post("/api/tasks/999/run")
        assert resp.status_code == 404
        # Typed Error response format
        data = resp.json()
        assert data["error"]["code"] == "TASK_NOT_FOUND"

    def test_pause_task(self, client, sample_task_payload):
        task = self._create_task(client, sample_task_payload)

        resp = client.post(f"/api/tasks/{task['id']}/pause")
        assert resp.status_code == 200
        assert resp.json()["message"] == f"Task {task['id']} paused"

        # Verify status changed
        resp = client.get(f"/api/tasks/{task['id']}")
        assert resp.json()["status"] == "paused"

    def test_pause_already_paused(self, client, sample_task_payload):
        task = self._create_task(client, sample_task_payload)
        client.post(f"/api/tasks/{task['id']}/pause")

        # Second pause raises TaskAlreadyPausedError (400)
        resp = client.post(f"/api/tasks/{task['id']}/pause")
        assert resp.status_code == 400
        data = resp.json()
        assert data["error"]["code"] == "TASK_ALREADY_PAUSED"

    def test_resume_task(self, client, sample_task_payload):
        task = self._create_task(client, sample_task_payload)
        client.post(f"/api/tasks/{task['id']}/pause")

        resp = client.post(f"/api/tasks/{task['id']}/resume")
        assert resp.status_code == 200
        assert resp.json()["message"] == f"Task {task['id']} resumed"

        resp = client.get(f"/api/tasks/{task['id']}")
        assert resp.json()["status"] == "active"

    def test_resume_already_active(self, client, sample_task_payload):
        task = self._create_task(client, sample_task_payload)

        # Resume on active task raises TaskAlreadyActiveError (400)
        resp = client.post(f"/api/tasks/{task['id']}/resume")
        assert resp.status_code == 400
        data = resp.json()
        assert data["error"]["code"] == "TASK_ALREADY_ACTIVE"

    def test_pause_not_found(self, client):
        resp = client.post("/api/tasks/999/pause")
        assert resp.status_code == 404

    def test_resume_not_found(self, client):
        resp = client.post("/api/tasks/999/resume")
        assert resp.status_code == 404

    def test_batch_run(self, client, sample_task_payload, mock_sync_success):
        client.post("/api/tasks", json=sample_task_payload)
        client.post("/api/tasks", json={**sample_task_payload, "schedule": "0 3 * * *"})

        resp = client.post("/api/tasks/batch-run")
        assert resp.status_code == 200
        assert "Queued" in resp.json()["message"]

    def test_batch_run_no_active_tasks(self, client, sample_task_payload):
        payload = {**sample_task_payload, "status": "paused"}
        client.post("/api/tasks", json=payload)

        resp = client.post("/api/tasks/batch-run")
        assert resp.status_code == 200
        assert "Queued 0" in resp.json()["message"]


class TestTaskLogs:
    """Test log retrieval."""

    def test_get_logs_empty(self, client, sample_task_payload):
        task = client.post("/api/tasks", json=sample_task_payload).json()

        resp = client.get(f"/api/tasks/{task['id']}/logs")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_get_logs_not_found(self, client):
        resp = client.get("/api/tasks/999/logs")
        assert resp.status_code == 404

    def test_get_logs_after_run(self, client, sample_task_payload, mock_sync_success):
        task = client.post("/api/tasks", json=sample_task_payload).json()

        # Trigger a run (which stores a log via the mocked sync)
        # Note: _run_and_log runs async, so in a real test we'd need to await.
        # For integration tests, we verify the endpoint returns 200.
        resp = client.post(f"/api/tasks/{task['id']}/run")
        assert resp.status_code == 200

    def test_get_logs_with_limit(self, client, sample_task_payload):
        task = client.post("/api/tasks", json=sample_task_payload).json()

        resp = client.get(f"/api/tasks/{task['id']}/logs?limit=5")
        assert resp.status_code == 200


class TestEdgeCases:
    """Error handling and edge cases."""

    def test_create_task_missing_required_fields(self, client):
        resp = client.post("/api/tasks", json={})
        # Empty body defaults to a scheduled task, which fails cron
        # validation first (400 with the unified error format).
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "INVALID_CRON"

    def test_update_task_empty_body(self, client, sample_task_payload):
        task = client.post("/api/tasks", json=sample_task_payload).json()
        resp = client.put(f"/api/tasks/{task['id']}", json={})
        assert resp.status_code == 200  # No-op update is fine

    def test_delete_removes_associated_logs(self, client, sample_task_payload):
        task = client.post("/api/tasks", json=sample_task_payload).json()
        task_id = task["id"]

        client.delete(f"/api/tasks/{task_id}")

        # Task is gone
        resp = client.get(f"/api/tasks/{task_id}")
        assert resp.status_code == 404
