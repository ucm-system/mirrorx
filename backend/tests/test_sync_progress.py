"""Tests for best-effort sync progress (inspect metadata + output parsing)."""

import asyncio
import json
import time
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from app.execution import (
    _state_lock,
    _sync_progress,
    execute_sync,
    get_sync_progress,
)
from app.models import SyncTask
from app.sync_engine import SyncResult, inspect_image_metadata


def _make_task(db_session, **overrides):
    task = SyncTask(
        source_image="docker.io/library/nginx:latest",
        target_image="registry.example.com/project/nginx:latest",
        task_type="once",
        status="active",
        src_tls_verify=True,
        dest_tls_verify=True,
        **overrides,
    )
    db_session.add(task)
    db_session.commit()
    return task


def _proc_with(payload: bytes, returncode: int = 0) -> MagicMock:
    proc = MagicMock()
    proc.communicate = AsyncMock(return_value=(payload, b""))
    proc.returncode = returncode
    proc.kill = MagicMock()
    return proc


def _single_manifest_info() -> dict:
    # Mirrors real skopeo output: Go-style capitalized "Size" keys.
    return {
        "Architecture": "amd64",
        "Os": "linux",
        "Layers": ["sha256:a", "sha256:b"],
        "LayersData": [
            {"Size": 100, "Digest": "sha256:a"},
            {"size": 200, "Digest": "sha256:b"},  # lowercase tolerated too
        ],
    }


class TestInspectImageMetadata:
    async def test_single_manifest_uses_layers_data_and_inspect_arch(self):
        procs = [
            _proc_with(json.dumps(_single_manifest_info()).encode()),
            _proc_with(json.dumps({"schemaVersion": 2, "layers": []}).encode()),
        ]

        async def fake_exec(*cmd, **kwargs):
            return procs.pop(0)

        with patch("asyncio.create_subprocess_exec", side_effect=fake_exec), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"):
            meta = await inspect_image_metadata("docker.io/library/nginx:latest", tls_verify=False)

        assert meta == {
            "layers_total": 2,
            "size_bytes": 300,
            "architectures": ["linux/amd64"],
            "blob_sizes": {"sha256:a": 100, "sha256:b": 200},
        }

    async def test_multi_arch_index_sums_all_platform_layers(self):
        cmds = []
        index = {
            "manifests": [
                {"digest": "sha256:child-amd64", "platform": {"os": "linux", "architecture": "amd64"}},
                {"digest": "sha256:child-arm64", "platform": {"os": "linux", "architecture": "arm64", "variant": "v7"}},
                # attestation entries ride along in copy --all and count too
                {"digest": "sha256:child-unknown", "platform": {"os": "unknown", "architecture": "unknown"}},
            ]
        }
        child_amd64 = {"layers": [{"size": 100}, {"size": 200}]}
        child_arm64 = {"layers": [{"size": 50}]}
        child_attestation = {"layers": [{"size": 10}]}
        procs = [
            _proc_with(json.dumps(_single_manifest_info()).encode()),   # inspect
            _proc_with(json.dumps(index).encode()),                     # inspect --raw
            _proc_with(json.dumps(child_amd64).encode()),               # child amd64
            _proc_with(json.dumps(child_arm64).encode()),               # child arm64
            _proc_with(json.dumps(child_attestation).encode()),         # child unknown
        ]

        async def fake_exec(*cmd, **kwargs):
            cmds.append(list(cmd))
            return procs.pop(0)

        with patch("asyncio.create_subprocess_exec", side_effect=fake_exec), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"):
            meta = await inspect_image_metadata("docker.io/library/nginx:latest")

        # copy --all replicates every manifest: denominator = 2+1+1 layers
        assert meta["layers_total"] == 4
        assert meta["size_bytes"] == 360
        assert meta["architectures"] == ["linux/amd64", "linux/arm64/v7"]
        # child refs must be tag-stripped: name@digest, never name:tag@digest
        child_cmds = [c for c in cmds if "--raw" in c and "@sha256:" in c[-1]]
        assert len(child_cmds) == 3
        for cmd in child_cmds:
            assert cmd[-1].startswith("docker://docker.io/library/nginx@sha256:")

    async def test_multi_arch_child_fetch_failure_falls_back_to_variant(self):
        index = {
            "manifests": [
                {"digest": "sha256:child-amd64", "platform": {"os": "linux", "architecture": "amd64"}},
                {"digest": "sha256:child-arm64", "platform": {"os": "linux", "architecture": "arm64"}},
            ]
        }
        procs = [
            _proc_with(json.dumps(_single_manifest_info()).encode()),
            _proc_with(json.dumps(index).encode()),
            _proc_with(b"not-json"),  # child amd64 fails
            _proc_with(b"not-json"),  # child arm64 fails
        ]

        async def fake_exec(*cmd, **kwargs):
            return procs.pop(0)

        with patch("asyncio.create_subprocess_exec", side_effect=fake_exec), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"):
            meta = await inspect_image_metadata("docker.io/library/nginx:latest")

        # falls back to default-variant totals instead of a partial sum
        assert meta["layers_total"] == 2
        assert meta["size_bytes"] == 300
        assert meta["architectures"] == ["linux/amd64", "linux/arm64"]

    async def test_skopeo_flags_order(self):
        calls = []

        async def fake_exec(*cmd, **kwargs):
            calls.append(list(cmd))
            return _proc_with(json.dumps(_single_manifest_info()).encode())

        with patch("asyncio.create_subprocess_exec", side_effect=fake_exec), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"):
            await inspect_image_metadata("docker.io/library/nginx:latest", tls_verify=False)

        assert "--raw" not in calls[0]
        assert "--raw" in calls[1]
        for cmd in calls:
            assert cmd[0] == "skopeo" or cmd[-1] == "docker://docker.io/library/nginx:latest"
            assert "--tls-verify=false" in cmd

    async def test_timeout_kills_process_and_returns_none(self):
        proc = MagicMock()
        proc.kill = MagicMock()

        async def hanging_communicate():
            await asyncio.sleep(30)
            return b"", b""

        proc.communicate = hanging_communicate

        async def fake_exec(*cmd, **kwargs):
            return proc

        with patch("asyncio.create_subprocess_exec", side_effect=fake_exec), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.sync_engine._INSPECT_TIMEOUT", 0.05):
            meta = await inspect_image_metadata("docker.io/library/nginx:latest")

        assert meta is None
        proc.kill.assert_called_once()

    async def test_nonzero_exit_returns_none(self):
        async def fake_exec(*cmd, **kwargs):
            return _proc_with(b"FATA[0000] unauthorized", returncode=1)

        with patch("asyncio.create_subprocess_exec", side_effect=fake_exec), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"):
            meta = await inspect_image_metadata("docker.io/library/nginx:latest")
        assert meta is None

    async def test_non_json_output_returns_none(self):
        async def fake_exec(*cmd, **kwargs):
            return _proc_with(b"not-json")

        with patch("asyncio.create_subprocess_exec", side_effect=fake_exec), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"):
            meta = await inspect_image_metadata("docker.io/library/nginx:latest")
        assert meta is None

    async def test_missing_skopeo_binary_skips_probe(self):
        exec_mock = MagicMock(side_effect=AssertionError("must not spawn"))

        with patch("app.sync_engine.shutil.which", return_value=None), \
             patch("asyncio.create_subprocess_exec", exec_mock):
            meta = await inspect_image_metadata("docker.io/library/nginx:latest")
        assert meta is None
        exec_mock.assert_not_called()


def _fake_sync_image(output_lines):
    """sync_image stand-in that feeds lines through the execution callback."""

    async def fake_sync_image(*, source, target, src_tls_verify, dest_tls_verify, on_output):
        for line in output_lines:
            if on_output:
                on_output(line)
        return SyncResult(
            success=True,
            output="\n".join(output_lines),
            error="",
            started_at=datetime.now(timezone.utc),
            finished_at=datetime.now(timezone.utc),
        )

    return fake_sync_image


class TestOutputProgressTracking:
    async def test_dedupes_blob_lines_and_cleans_up(self, db_session):
        task = _make_task(db_session)
        lines = [
            "Copying blob sha256:AAA",
            "Copying blob sha256:bbb",
            "Copying blob sha256:AAA",  # retry re-print -> dedupe
            "Copying config sha256:ccc",  # config is not a layer
            "Writing manifest to image destination",
        ]
        captured = {}

        async def fake_sync(**kwargs):
            for line in lines:
                kwargs["on_output"](line)
            captured["progress"] = get_sync_progress(task.id)
            return SyncResult(
                success=True, output="\n".join(lines), error="",
                started_at=datetime.now(timezone.utc),
                finished_at=datetime.now(timezone.utc),
            )

        metadata = {
            "layers_total": 4,
            "size_bytes": 1000,
            "architectures": ["linux/amd64"],
            "blob_sizes": {"aaa": 100, "bbb": 150},
        }
        with patch("app.execution.sync_image", fake_sync), \
             patch("app.execution.inspect_image_metadata", AsyncMock(return_value=metadata)):
            await execute_sync(task.id, force=True)

        progress = captured["progress"]
        assert progress["layers_done"] == 2
        # byte-weighted: (100 + 150) / 1000
        assert progress["percent"] == 25
        assert progress["architectures"] == ["linux/amd64"]
        # rate needs a >=6s window; the sync finished in ms
        assert progress["rate_bytes_per_sec"] is None
        # Registry entry is gone once the execution finishes
        assert get_sync_progress(task.id) is None

    async def test_probe_failure_does_not_block_sync(self, db_session):
        task = _make_task(db_session)

        with patch("app.execution.sync_image", _fake_sync_image(["Copying blob sha256:a"])), \
             patch("app.execution.inspect_image_metadata", AsyncMock(return_value=None)):
            await execute_sync(task.id, force=True)

        assert get_sync_progress(task.id) is None
        db_session.expire_all()  # drop the stale identity-map copy
        refreshed = db_session.get(SyncTask, task.id)
        assert refreshed.last_status == "success"

    async def test_inspect_metadata_is_mockable_via_execution(self, db_session):
        """The execution layer imports inspect by name so tests patch app.execution."""
        task = _make_task(db_session)
        inspect_mock = AsyncMock(return_value={"layers_total": 1, "size_bytes": 5, "architectures": []})

        with patch("app.execution.sync_image", _fake_sync_image([])), \
             patch("app.execution.inspect_image_metadata", inspect_mock):
            await execute_sync(task.id, force=True)

        inspect_mock.assert_awaited_once_with(
            "docker.io/library/nginx:latest", tls_verify=True,
        )


class TestProgressSnapshot:
    def test_bytes_weighted_percent_caps_at_99(self):
        with _state_lock:
            _sync_progress[9999] = {
                "layers_total": 2,
                "size_bytes": 1000,
                "architectures": [],
                "blob_sizes": {"a": 500, "b": 500},
                "started": {"a", "b"},
                "cum_bytes": 1000,
                "history": [(time.monotonic(), 1000)],
            }
        try:
            assert get_sync_progress(9999)["percent"] == 99
        finally:
            with _state_lock:
                _sync_progress.pop(9999, None)

    def test_layer_ratio_fallback_without_blob_sizes(self):
        with _state_lock:
            _sync_progress[9997] = {
                "layers_total": 4,
                "size_bytes": 1000,
                "architectures": [],
                "started": {"a", "b"},
                "cum_bytes": 0,
                "history": [(time.monotonic(), 0)],
            }
        try:
            # no blob_sizes -> layer-based percent (2/4)
            assert get_sync_progress(9997)["percent"] == 50
        finally:
            with _state_lock:
                _sync_progress.pop(9997, None)

    def test_rate_from_sliding_window(self):
        now = time.monotonic()
        with _state_lock:
            _sync_progress[9996] = {
                "layers_total": 4,
                "size_bytes": 1000,
                "architectures": [],
                "blob_sizes": {"a": 250, "b": 250, "c": 250},
                "started": {"a", "b", "c"},
                "cum_bytes": 750,
                "history": [(now - 10, 250)],
            }
        try:
            progress = get_sync_progress(9996)
            # (750 - 250) bytes over ~10s；dt 含测试执行抖动，用区间断言
            assert 40 <= progress["rate_bytes_per_sec"] <= 50
            assert progress["percent"] == 75
        finally:
            with _state_lock:
                _sync_progress.pop(9996, None)

    def test_rate_none_before_window(self):
        with _state_lock:
            _sync_progress[9995] = {
                "layers_total": 4,
                "size_bytes": 1000,
                "architectures": [],
                "blob_sizes": {"a": 250},
                "started": {"a"},
                "cum_bytes": 250,
                "history": [(time.monotonic(), 0)],
            }
        try:
            assert get_sync_progress(9995)["rate_bytes_per_sec"] is None
        finally:
            with _state_lock:
                _sync_progress.pop(9995, None)

    def test_zero_total_returns_none(self):
        with _state_lock:
            _sync_progress[9994] = {
                "layers_total": 0,
                "size_bytes": 0,
                "architectures": [],
                "started": set(),
                "cum_bytes": 0,
                "history": [(time.monotonic(), 0)],
            }
        try:
            assert get_sync_progress(9994) is None
        finally:
            with _state_lock:
                _sync_progress.pop(9994, None)


class TestApiSyncProgress:
    def test_running_tasks_carry_progress(self, client, db_session):
        task = _make_task(db_session, last_status="running")
        with _state_lock:
            _sync_progress[task.id] = {
                "layers_total": 12,
                "size_bytes": 1288490188,
                "architectures": ["linux/amd64", "linux/arm64"],
                "started": {"a", "b", "c", "d", "e"},
                "cum_bytes": 0,
                "history": [(time.monotonic(), 0)],
            }
        try:
            items = client.get("/api/tasks").json()["items"]
            assert items[0]["sync_progress"]["percent"] == 42  # 5/12
            assert items[0]["sync_progress"]["size_bytes"] == 1288490188
            assert items[0]["sync_progress"]["architectures"] == ["linux/amd64", "linux/arm64"]

            detail = client.get(f"/api/tasks/{task.id}").json()
            assert detail["sync_progress"]["percent"] == 42
        finally:
            with _state_lock:
                _sync_progress.pop(task.id, None)

    def test_finished_tasks_have_no_progress(self, client, db_session):
        task = _make_task(db_session, last_status="success")
        resp = client.get("/api/tasks").json()["items"][0]
        assert resp["sync_progress"] is None
        assert client.get(f"/api/tasks/{task.id}").json()["sync_progress"] is None
