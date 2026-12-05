"""Contract tests for the simplified Agent API."""

from unittest.mock import AsyncMock, patch

from app.config import settings
from app.features.tasks.service import TaskService
from app.models import SyncTask


IMPORT_URL = "/api/agent/import"
SOURCE_IMAGE = "docker.io/library/nginx:latest"
TARGET_REGISTRY = "registry.example.com/project"


def import_payload(**overrides):
    payload = {
        "images": [SOURCE_IMAGE],
        "target_registry": TARGET_REGISTRY,
        "execute": True,
    }
    payload.update(overrides)
    return payload


def test_import_execute_queues_exactly_once(client, db_session):
    """Creation owns the queue transition; run_task must not be called again."""
    with patch("app.queue_runner._poll_and_dispatch", new=AsyncMock()), \
         patch.object(TaskService, "run_task") as run_task:
        resp = client.post(IMPORT_URL, json=import_payload())

    assert resp.status_code == 200
    data = resp.json()
    assert data["success_count"] == 1
    assert data["failed_count"] == 0
    result = data["results"][0]
    assert result["success"] is True
    assert result["queued"] is True
    assert result["target_image"] == f"{TARGET_REGISTRY}/nginx:latest"
    assert "created and queued" in data["message"]
    run_task.assert_not_called()

    task = db_session.get(SyncTask, result["task_id"])
    assert task.status == "active"
    assert task.last_status == "queued"


def test_import_without_execute_creates_active_unqueued_task(client, db_session):
    with patch("app.queue_runner._poll_and_dispatch", new=AsyncMock()):
        resp = client.post(IMPORT_URL, json=import_payload(execute=False))

    assert resp.status_code == 200
    result = resp.json()["results"][0]
    assert result["success"] is True
    assert result["queued"] is False
    assert "created without queueing" in resp.json()["message"]

    task = db_session.get(SyncTask, result["task_id"])
    assert task.status == "active"
    assert task.last_status in (None, "")
    assert task.src_tls_verify is False
    assert task.dest_tls_verify is False


def test_import_reports_partial_failures(client):
    resp = client.post(
        IMPORT_URL,
        json=import_payload(images=[SOURCE_IMAGE, ""], execute=False),
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 2
    assert data["success_count"] == 1
    assert data["failed_count"] == 1
    assert data["results"][0]["success"] is True
    assert data["results"][1]["success"] is False
    assert data["results"][1]["task_id"] is None
    assert data["results"][1]["error"]


def test_agent_status_and_not_found(client):
    created = client.post(IMPORT_URL, json=import_payload(execute=False)).json()
    task_id = created["results"][0]["task_id"]

    resp = client.get(f"/api/agent/status/{task_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["task_id"] == task_id
    assert data["source_image"] == SOURCE_IMAGE
    assert data["status"] == "active"
    assert data["last_status"] in (None, "")
    assert data["is_running"] is False

    missing = client.get("/api/agent/status/999999")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "TASK_NOT_FOUND"


def test_agent_health_reports_application_version(client):
    resp = client.get("/api/agent/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["version"] == settings.APP_VERSION
    assert data["concurrency"]["max_concurrent"] == 3


def test_import_rejects_oversized_batch(client):
    resp = client.post(IMPORT_URL, json=import_payload(images=[SOURCE_IMAGE] * 101))
    assert resp.status_code == 422
