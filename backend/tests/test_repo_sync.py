"""Tests for the repo-sync producer: expansion into queued child tasks."""

import asyncio

import pytest
from unittest.mock import AsyncMock, patch

from app.features.sync.discovery import DiscoveryError
from app.features.sync.repo_sync import run_repo_sync
from app.models import SyncTask


@pytest.fixture
def repo_parent(db_session):
    task = SyncTask(
        source_image="",
        target_image="",
        schedule="0 2 * * *",
        task_type="repo",
        status="active",
        last_status="queued",
        source_repo="quay.io/ascend/vllm-ascend",
        target_repo="registry.example.com/your-project",
        repo_scope="image",
        src_tls_verify=True,
        dest_tls_verify=True,
    )
    db_session.add(task)
    db_session.commit()
    db_session.refresh(task)
    return task


async def _run(parent_id: int):
    await run_repo_sync(parent_id)


def _children(db_session, parent_id):
    return db_session.query(SyncTask).filter(SyncTask.parent_id == parent_id).all()


async def _hang(*args, **kwargs):
    await asyncio.sleep(3600)


class TestExpansion:
    @pytest.mark.asyncio
    async def test_expands_missing_tags(self, db_session, repo_parent):
        with patch("app.features.sync.repo_sync.list_tags",
                   new=AsyncMock(side_effect=[["v1", "v2", "v3"], ["v1"]])) as m:
            await run_repo_sync(repo_parent.id)

        # Source list-tags called once, target diff once.
        assert m.await_count == 2
        children = _children(db_session, repo_parent.id)
        assert len(children) == 2  # v2 and v3 (v1 exists on target)
        sources = sorted(c.source_image for c in children)
        assert sources == [
            "quay.io/ascend/vllm-ascend:v2",
            "quay.io/ascend/vllm-ascend:v3",
        ]
        assert all(c.target_image == f"registry.example.com/your-project/ascend/vllm-ascend:{c.source_image.rsplit(':', 1)[1]}" for c in children)
        assert all(c.task_type == "once" for c in children)
        assert all(c.last_status == "queued" for c in children)
        assert all(c.status == "active" for c in children)

        db_session.refresh(repo_parent)
        assert repo_parent.last_status == "success"
        assert repo_parent.last_run_time is not None

    @pytest.mark.asyncio
    async def test_tag_filter(self, db_session, repo_parent):
        repo_parent.tag_filter = r"^v\d+$"
        db_session.commit()
        with patch("app.features.sync.repo_sync.list_tags",
                   new=AsyncMock(side_effect=[["latest", "v1", "v2"], []])):
            await run_repo_sync(repo_parent.id)
        children = _children(db_session, repo_parent.id)
        assert sorted(c.source_image for c in children) == [
            "quay.io/ascend/vllm-ascend:v1",
            "quay.io/ascend/vllm-ascend:v2",
        ]

    @pytest.mark.asyncio
    async def test_namespace_scope(self, db_session, repo_parent):
        repo_parent.source_repo = "quay.io/ascend"
        repo_parent.repo_scope = "namespace"
        db_session.commit()
        repos = ["quay.io/ascend/a", "quay.io/ascend/b"]
        tags_by_repo = {
            "quay.io/ascend/a": ["t1"],
            "quay.io/ascend/b": ["t2"],
            "registry.example.com/your-project/ascend/a": [],
            "registry.example.com/your-project/ascend/b": [],
        }
        with patch("app.features.sync.repo_sync.list_repositories",
                   new=AsyncMock(return_value=repos)), \
             patch("app.features.sync.repo_sync.list_tags",
                   new=AsyncMock(side_effect=lambda ref, tls_verify=True: list(tags_by_repo[ref]))):
            await run_repo_sync(repo_parent.id)

        children = _children(db_session, repo_parent.id)
        # Relative path includes the 'ascend' namespace layer.
        assert sorted(c.target_image for c in children) == [
            "registry.example.com/your-project/ascend/a:t1",
            "registry.example.com/your-project/ascend/b:t2",
        ]

    @pytest.mark.asyncio
    async def test_all_tags_already_synced(self, db_session, repo_parent):
        with patch("app.features.sync.repo_sync.list_tags",
                   new=AsyncMock(side_effect=[["v1"], ["v1"]])):
            await run_repo_sync(repo_parent.id)
        assert _children(db_session, repo_parent.id) == []
        db_session.refresh(repo_parent)
        assert repo_parent.last_status == "success"

    @pytest.mark.asyncio
    async def test_discovery_failure_marks_parent_failed(self, db_session, repo_parent):
        with patch("app.features.sync.repo_sync.list_tags",
                   new=AsyncMock(side_effect=DiscoveryError("unauthorized"))):
            await run_repo_sync(repo_parent.id)
        assert _children(db_session, repo_parent.id) == []
        db_session.refresh(repo_parent)
        assert repo_parent.last_status == "failed"

    @pytest.mark.asyncio
    async def test_in_flight_children_skip(self, db_session, repo_parent):
        # A child from a previous run is still queued.
        db_session.add(SyncTask(
            source_image="quay.io/ascend/vllm-ascend:v1",
            target_image="registry.example.com/your-project/vllm-ascend:v1",
            schedule="", task_type="once", status="active", last_status="queued",
            parent_id=repo_parent.id,
        ))
        db_session.commit()

        with patch("app.features.sync.repo_sync.list_tags", new=AsyncMock()) as m:
            await run_repo_sync(repo_parent.id)
        m.assert_not_awaited()  # discovery never ran
        # A new child was not created beyond the existing one.
        assert len(_children(db_session, repo_parent.id)) == 1
        db_session.refresh(repo_parent)
        assert repo_parent.last_status == "success"

    @pytest.mark.asyncio
    async def test_cancelled_marks_parent_cancelled(self, db_session, repo_parent):
        from app.execution import request_cancel
        request_cancel(repo_parent.id)
        try:
            with patch("app.features.sync.repo_sync.list_tags", side_effect=_hang):
                # Cancel the running producer mid-discovery.
                task = asyncio.create_task(run_repo_sync(repo_parent.id))
                await asyncio.sleep(0.1)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
        finally:
            from app.execution import unregister_execution
            unregister_execution(repo_parent.id)

        db_session.refresh(repo_parent)
        assert repo_parent.last_status == "cancelled"