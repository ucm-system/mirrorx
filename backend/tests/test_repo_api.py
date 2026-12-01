"""API tests for repo-sync tasks: creation validation, filtering, cascade delete."""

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


class TestRepoTaskCreation:
    def test_create_repo_task(self, client):
        resp = client.post("/api/tasks", json=REPO_PAYLOAD)
        assert resp.status_code == 201
        data = resp.json()
        assert data["task_type"] == "repo"
        assert data["source_repo"] == "quay.io/ascend/vllm-ascend"
        assert data["repo_scope"] == "image"
        assert data["parent_id"] is None

    def test_create_repo_task_default_scope(self, client):
        payload = {**REPO_PAYLOAD, "repo_scope": None}
        resp = client.post("/api/tasks", json=payload)
        assert resp.status_code == 201
        assert resp.json()["repo_scope"] == "image"

    def test_create_repo_missing_repos(self, client):
        payload = {**REPO_PAYLOAD, "source_repo": None}
        resp = client.post("/api/tasks", json=payload)
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "VALIDATION_ERROR"

    def test_create_repo_invalid_scope(self, client):
        payload = {**REPO_PAYLOAD, "repo_scope": "everything"}
        resp = client.post("/api/tasks", json=payload)
        assert resp.status_code == 400

    def test_create_repo_without_cron_runs_once(self, client):
        payload = {**REPO_PAYLOAD, "schedule": ""}
        resp = client.post("/api/tasks", json=payload)
        assert resp.status_code == 201
        data = resp.json()
        assert data["task_type"] == "repo"
        assert data["schedule"] in ("", None)
        # 无 cron 的仓库任务创建即排队执行
        assert data["last_status"] == "queued"

    def test_create_repo_invalid_cron(self, client):
        payload = {**REPO_PAYLOAD, "schedule": "not-a-cron"}
        resp = client.post("/api/tasks", json=payload)
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "INVALID_CRON"

    def test_regular_task_requires_images(self, client):
        resp = client.post("/api/tasks", json={
            "task_type": "once",
            "schedule": "",
            "status": "active",
        })
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "VALIDATION_ERROR"

    def test_batch_rejects_repo_type(self, client):
        resp = client.post("/api/tasks/batch", json={"tasks": [
            {"source_image": "docker.io/library/nginx:latest",
             "target_image": "reg.example.com/nginx:latest",
             "task_type": "once"},
            {**REPO_PAYLOAD},
        ]})
        assert resp.status_code == 201
        data = resp.json()
        assert data["total_created"] == 1
        assert data["total_failed"] == 1


class TestChildrenFiltering:
    def test_list_children_by_parent_id(self, client, db_session):
        parent = client.post("/api/tasks", json=REPO_PAYLOAD).json()
        child = client.post("/api/tasks", json={
            "source_image": "quay.io/ascend/vllm-ascend:v1",
            "target_image": "registry.example.com/your-project/vllm-ascend:v1",
            "task_type": "once",
            "status": "active",
        }).json()
        # Simulate the producer linking the child to the parent.
        task = db_session.get(SyncTask, child["id"])
        task.parent_id = parent["id"]
        db_session.commit()

        resp = client.get(f"/api/tasks?parent_id={parent['id']}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["id"] == child["id"]
        assert data["items"][0]["parent_id"] == parent["id"]

        # Without the filter, only top-level tasks are visible (children are hidden
        # from the main list by default).
        resp = client.get("/api/tasks")
        assert resp.json()["total"] == 1  # parent only; child excluded


class TestCascadeDelete:
    def test_delete_parent_removes_children(self, client, db_session):
        parent = client.post("/api/tasks", json=REPO_PAYLOAD).json()
        child = client.post("/api/tasks", json={
            "source_image": "quay.io/ascend/vllm-ascend:v1",
            "target_image": "registry.example.com/your-project/vllm-ascend:v1",
            "task_type": "once",
            "status": "active",
        }).json()

        task = db_session.get(SyncTask, child["id"])
        task.parent_id = parent["id"]
        task.last_status = "queued"  # still in queue
        db_session.commit()

        resp = client.delete(f"/api/tasks/{parent['id']}")
        assert resp.status_code == 200

        # Parent and child both gone.
        assert client.get(f"/api/tasks/{parent['id']}").status_code == 404
        assert client.get(f"/api/tasks/{child['id']}").status_code == 404