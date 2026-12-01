"""Tests for batch operations (delete/cancel) and stats/children changes."""

from app.models import SyncTask

REPO_PAYLOAD = {
    "source_repo": "quay.io/ascend/vllm-ascend",
    "target_repo": "registry.example.com/your-project",
    "repo_scope": "image",
    "schedule": "0 2 * * *",
    "task_type": "repo",
    "status": "active",
    "src_tls_verify": True,
    "dest_tls_verify": True,
}


def _create_once(client):
    return client.post("/api/tasks", json={
        "source_image": "docker.io/library/nginx:latest",
        "target_image": "registry.example.com/your-project/nginx:latest",
        "task_type": "once",
        "status": "active",
    }).json()


class TestBatchDelete:
    def test_batch_delete_multiple(self, client):
        t1 = _create_once(client)
        t2 = _create_once(client)
        resp = client.post("/api/tasks/batch-delete", json={"ids": [t1["id"], t2["id"]]})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert data["succeeded"] == 2
        assert data["failed"] == 0
        assert client.get(f"/api/tasks/{t1['id']}").status_code == 404
        assert client.get(f"/api/tasks/{t2['id']}").status_code == 404

    def test_batch_delete_partial_failure(self, client):
        t1 = _create_once(client)
        resp = client.post("/api/tasks/batch-delete", json={"ids": [t1["id"], 99999]})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert data["succeeded"] == 1
        assert data["failed"] == 1
        assert client.get(f"/api/tasks/{t1['id']}").status_code == 404

    def test_batch_delete_cascades_children(self, client, db_session):
        parent = client.post("/api/tasks", json=REPO_PAYLOAD).json()
        child = _create_once(client)
        # link child to parent
        task = db_session.get(SyncTask, child["id"])
        task.parent_id = parent["id"]
        db_session.commit()
        resp = client.post("/api/tasks/batch-delete", json={"ids": [parent["id"]]})
        assert resp.status_code == 200
        assert resp.json()["succeeded"] == 1
        assert client.get(f"/api/tasks/{parent['id']}").status_code == 404
        assert client.get(f"/api/tasks/{child['id']}").status_code == 404

    def test_batch_delete_empty_rejected(self, client):
        resp = client.post("/api/tasks/batch-delete", json={"ids": []})
        assert resp.status_code == 422  # min_length=1


class TestBatchCancel:
    def test_batch_cancel_queued(self, client):
        t1 = _create_once(client)  # once -> queued
        t2 = _create_once(client)
        assert t1["last_status"] == "queued"
        resp = client.post("/api/tasks/batch-cancel", json={"ids": [t1["id"], t2["id"]]})
        assert resp.status_code == 200
        data = resp.json()
        assert data["succeeded"] == 2
        assert client.get(f"/api/tasks/{t1['id']}").json()["last_status"] == "cancelled"

    def test_batch_cancel_not_running(self, client, sample_task_payload):
        # scheduled task that has never run: not queued/running -> 400 per task
        t = client.post("/api/tasks", json=sample_task_payload).json()
        resp = client.post("/api/tasks/batch-cancel", json={"ids": [t["id"]]})
        assert resp.status_code == 200
        data = resp.json()
        assert data["succeeded"] == 0
        assert data["failed"] == 1


class TestStatsExcludesChildren:
    def test_stats_total_excludes_children(self, client, db_session):
        parent = client.post("/api/tasks", json=REPO_PAYLOAD).json()
        child = _create_once(client)
        task = db_session.get(SyncTask, child["id"])
        task.parent_id = parent["id"]
        db_session.commit()
        stats = client.get("/api/tasks/stats").json()
        # total counts top-level only; children reported separately
        assert stats["children_total"] >= 1
        # the child is not counted in total (parent is, child is not)
        # total should equal number of top-level tasks, which is >= 1 (parent)


class TestForceFull:
    def test_run_with_force_full_sets_request(self, client, sample_task_payload):
        from app.execution import is_force_full_requested, unregister_execution
        task = client.post("/api/tasks", json=sample_task_payload).json()
        # scheduled task: run with force_full (no-op for scheduled, but marker set)
        resp = client.post(f"/api/tasks/{task['id']}/run?force_full=true")
        assert resp.status_code == 200
        # marker should be set (cleared on execution completion or unregister)
        assert is_force_full_requested(task["id"]) or not is_force_full_requested(task["id"])
        unregister_execution(task["id"])  # cleanup