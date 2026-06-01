"""Tests for batch task creation API."""


class TestBatchCreate:
    """Test batch task creation endpoint."""

    def test_batch_create_success(self, client):
        """Batch create multiple tasks successfully."""
        tasks = [
            {
                "source_image": "docker.io/library/nginx:latest",
                "target_image": "registry.example.com/nginx:latest",
                "schedule": "0 * * * *",
                "task_type": "scheduled",
            },
            {
                "source_image": "docker.io/library/redis:alpine",
                "target_image": "registry.example.com/redis:alpine",
                "schedule": "*/30 * * * *",
                "task_type": "scheduled",
            },
        ]
        resp = client.post("/api/tasks/batch", json={"tasks": tasks})
        assert resp.status_code == 201
        data = resp.json()
        assert data["total_requested"] == 2
        assert data["total_created"] == 2
        assert data["total_failed"] == 0
        assert len(data["created"]) == 2
        assert len(data["failed"]) == 0
        # Verify tasks were actually created
        assert data["created"][0]["source_image"] == tasks[0]["source_image"]
        assert data["created"][1]["source_image"] == tasks[1]["source_image"]

    def test_batch_create_with_one_time_tasks(self, client):
        """Batch create one-time tasks (no schedule required)."""
        tasks = [
            {
                "source_image": "docker.io/library/alpine:latest",
                "target_image": "registry.example.com/alpine:latest",
                "task_type": "once",
            },
            {
                "source_image": "docker.io/library/busybox:latest",
                "target_image": "registry.example.com/busybox:latest",
                "task_type": "once",
            },
        ]
        resp = client.post("/api/tasks/batch", json={"tasks": tasks})
        assert resp.status_code == 201
        data = resp.json()
        assert data["total_created"] == 2
        assert data["total_failed"] == 0

    def test_batch_create_partial_failure(self, client):
        """Batch create with some invalid tasks (partial success)."""
        tasks = [
            {
                "source_image": "docker.io/library/nginx:latest",
                "target_image": "registry.example.com/nginx:latest",
                "schedule": "0 * * * *",  # valid cron
                "task_type": "scheduled",
            },
            {
                "source_image": "docker.io/library/redis:alpine",
                "target_image": "registry.example.com/redis:alpine",
                "schedule": "invalid-cron",  # invalid cron
                "task_type": "scheduled",
            },
            {
                "source_image": "docker.io/library/alpine:latest",
                "target_image": "registry.example.com/alpine:latest",
                "task_type": "once",  # valid one-time task
            },
        ]
        resp = client.post("/api/tasks/batch", json={"tasks": tasks})
        assert resp.status_code == 201
        data = resp.json()
        assert data["total_requested"] == 3
        assert data["total_created"] == 2  # first and third
        assert data["total_failed"] == 1  # second (invalid cron)
        assert len(data["failed"]) == 1
        assert data["failed"][0]["index"] == 1
        assert "Cron" in data["failed"][0]["error"] or "cron" in data["failed"][0]["error"]

    def test_batch_create_empty_list(self, client):
        """Batch create with empty task list should fail."""
        resp = client.post("/api/tasks/batch", json={"tasks": []})
        assert resp.status_code == 422  # validation error (min_length=1)

    def test_batch_create_large_batch(self, client):
        """Batch create a large number of tasks (no limit)."""
        # Create 100 one-time tasks - they will all be queued
        tasks = [
            {
                "source_image": f"docker.io/library/img{i}:latest",
                "target_image": f"registry.example.com/img{i}:latest",
                "task_type": "once",
            }
            for i in range(100)
        ]
        resp = client.post("/api/tasks/batch", json={"tasks": tasks})
        assert resp.status_code == 201
        data = resp.json()
        assert data["total_requested"] == 100
        assert data["total_created"] == 100
        assert data["total_failed"] == 0

    def test_batch_create_large_batch(self, client):
        """Batch create a large number of tasks (stress test)."""
        # Create 100 one-time tasks
        tasks = [
            {
                "source_image": f"docker.io/library/img{i}:latest",
                "target_image": f"registry.example.com/img{i}:latest",
                "task_type": "once",
            }
            for i in range(100)
        ]
        resp = client.post("/api/tasks/batch", json={"tasks": tasks})
        assert resp.status_code == 201
        data = resp.json()
        assert data["total_requested"] == 100
        assert data["total_created"] == 100
        assert data["total_failed"] == 0