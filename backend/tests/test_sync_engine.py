"""Tests for sync_engine.py -- skopeo subprocess wrapper."""

import asyncio
import os
import sys
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.sync_engine import (
    SyncResult,
    _build_env,
    _build_skopeo_command,
    sync_image,
)


def _make_success_proc():
    """Build a mock skopeo subprocess that prints one line and exits 0.

    pid points far beyond any real PID so that a POSIX killpg/getpgid probe
    in _kill_process_tree hits ProcessLookupError instead of a real process.
    """
    mock_stdout = MagicMock()
    mock_stdout.readline = AsyncMock(side_effect=[b"Done.\n", b""])
    proc = MagicMock()
    proc.returncode = 0
    proc.stdout = mock_stdout
    proc.wait = AsyncMock(return_value=None)
    proc.pid = 1 << 30
    return proc


class TestBuildSkopeoCommand:
    """Validate skopeo command construction."""

    def test_basic_command(self):
        cmd = _build_skopeo_command("src", "dst")
        assert cmd[0] == "skopeo"
        assert "copy" in cmd
        assert "--all" in cmd
        assert "docker://src" in cmd
        assert "docker://dst" in cmd

    def test_with_auth_file(self):
        with patch("os.path.isfile", return_value=True):
            cmd = _build_skopeo_command("src", "dst")
            assert any("--authfile=" in c for c in cmd)

    def test_without_auth_file(self):
        with patch("os.path.isfile", return_value=False):
            cmd = _build_skopeo_command("src", "dst")
            assert not any("--authfile=" in c for c in cmd)

    def test_tls_verify_false(self):
        cmd = _build_skopeo_command("src", "dst", src_tls_verify=False, dest_tls_verify=False)
        assert "--src-tls-verify=false" in cmd
        assert "--dest-tls-verify=false" in cmd

    def test_no_proxy_flags_in_command(self):
        """Proxy is passed via env vars, not command flags."""
        cmd = _build_skopeo_command("src", "dst")
        assert not any("--src-proxy" in c for c in cmd)
        assert not any("--dest-proxy" in c for c in cmd)

    def test_per_registry_proxy_flags_when_configured(self):
        """SKOPEO_SRC_PROXY/SKOPEO_DEST_PROXY add skopeo's native proxy flags."""
        with patch("app.sync_engine.settings.SKOPEO_SRC_PROXY", "http://10.0.0.9:8080"), \
             patch("app.sync_engine.settings.SKOPEO_DEST_PROXY", "http://10.0.0.10:8080"):
            cmd = _build_skopeo_command("src", "dst")
        assert "--src-proxy=http://10.0.0.9:8080" in cmd
        assert "--dest-proxy=http://10.0.0.10:8080" in cmd

    def test_debug_absent_by_default(self):
        """SKOPEO_DEBUG defaults to False: no global --debug flag."""
        cmd = _build_skopeo_command("src", "dst")
        assert "--debug" not in cmd

    def test_debug_flag_precedes_subcommand(self):
        """SKOPEO_DEBUG=1 injects the global --debug before `copy`."""
        with patch("app.sync_engine.settings.SKOPEO_DEBUG", True):
            cmd = _build_skopeo_command("src", "dst")
        assert cmd[0] == "skopeo"
        assert cmd[1] == "--debug"
        assert cmd[2] == "copy"


class TestBuildEnv:
    """Validate environment variable handling."""

    def test_preserves_system_env(self):
        """_build_env returns a copy of the current environment."""
        with patch.dict(os.environ, {
            "HTTP_PROXY": "http://sys:8080",
            "HTTPS_PROXY": "http://sys:8080",
            "NO_PROXY": "localhost,registry.local",
            "CUSTOM_VAR": "value",
        }, clear=True):
            env = _build_env()
            assert env.get("HTTP_PROXY") == "http://sys:8080"
            assert env.get("HTTPS_PROXY") == "http://sys:8080"
            assert env.get("NO_PROXY") == "localhost,registry.local"
            assert env.get("CUSTOM_VAR") == "value"

    def test_preserves_no_proxy(self):
        """System NO_PROXY is preserved as-is."""
        with patch.dict(os.environ, {"NO_PROXY": "127.0.0.1,10.*"}):
            env = _build_env()
            assert env.get("NO_PROXY") == "127.0.0.1,10.*"


class TestSyncImage:
    """Validate the main sync_image async function."""

    @pytest.mark.asyncio
    async def test_skopeo_not_found(self):
        """Returns failure when skopeo is not installed."""
        with patch("app.sync_engine.shutil.which", return_value=None), \
             patch("app.sync_engine.settings.SKOPEO_PATH", "/nonexistent/skopeo"):
            result = await sync_image("src", "dst")
            assert result.success is False
            assert "not found" in result.error

    @pytest.mark.asyncio
    async def test_sync_success(self):
        """Returns success when skopeo exits with code 0."""
        mock_stdout = AsyncMock()
        mock_stdout.readline = AsyncMock(side_effect=[b"Copying layers...\n", b"Done.\n", b""])
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stdout = mock_stdout
        mock_proc.wait = AsyncMock(return_value=None)

        with patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("asyncio.create_subprocess_exec", return_value=mock_proc):
            result = await sync_image("src", "dst", retry_count=1)
            assert result.success is True
            assert result.error == ""
            assert "Copying layers" in result.output

    @pytest.mark.asyncio
    async def test_sync_failure_nonzero_exit(self):
        """Returns failure when skopeo exits with non-zero code."""
        mock_stdout = AsyncMock()
        mock_stdout.readline = AsyncMock(side_effect=[b"FATA[0000] unauthorized\n", b""])
        mock_proc = MagicMock()
        mock_proc.returncode = 1
        mock_proc.stdout = mock_stdout
        mock_proc.wait = AsyncMock(return_value=None)

        with patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("asyncio.create_subprocess_exec", return_value=mock_proc):
            result = await sync_image("src", "dst", retry_count=1)
            assert result.success is False
            assert "unauthorized" in result.error

    @pytest.mark.asyncio
    async def test_sync_timeout(self):
        """Returns failure on total attempt timeout (asyncio.TimeoutError)."""
        mock_stdout = AsyncMock()
        mock_stdout.readline = AsyncMock(side_effect=asyncio.TimeoutError())
        mock_proc = MagicMock()
        mock_proc.stdout = mock_stdout
        mock_proc.pid = 1 << 30
        mock_proc.kill = MagicMock()
        mock_proc.wait = AsyncMock(return_value=None)

        with patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("asyncio.create_subprocess_exec", return_value=mock_proc), \
             patch("app.sync_engine.settings.SYNC_TIMEOUT", 1):
            result = await sync_image("src", "dst", retry_count=1)
            assert result.success is False
            assert "timed out" in result.error
            # Timeout message must distinguish the total attempt budget
            assert "total" in result.error

    @pytest.mark.asyncio
    async def test_retry_on_failure(self):
        """Retries the specified number of times before giving up."""
        call_count = 0

        def make_proc():
            nonlocal call_count
            mock_stdout = AsyncMock()
            mock_stdout.readline = AsyncMock(side_effect=[b"FATA network error\n", b""])
            p = MagicMock()
            p.returncode = 1
            p.stdout = mock_stdout
            p.wait = AsyncMock(return_value=None)
            call_count += 1
            return p

        with patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("asyncio.create_subprocess_exec", side_effect=lambda *a, **k: make_proc()):
            result = await sync_image("src", "dst", retry_count=3)
            assert result.success is False
            assert call_count == 3

    @pytest.mark.asyncio
    async def test_retry_succeeds_on_second_attempt(self):
        """Succeeds if the first attempt fails but the second succeeds."""
        call_count = 0

        def make_proc():
            nonlocal call_count
            call_count += 1
            mock_stdout = AsyncMock()
            if call_count == 1:
                mock_stdout.readline = AsyncMock(side_effect=[b"FATA transient error\n", b""])
                p = MagicMock()
                p.returncode = 1
            else:
                mock_stdout.readline = AsyncMock(side_effect=[b"Done.\n", b""])
                p = MagicMock()
                p.returncode = 0
            p.stdout = mock_stdout
            p.wait = AsyncMock(return_value=None)
            return p

        with patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("asyncio.create_subprocess_exec", side_effect=lambda *a, **k: make_proc()):
            result = await sync_image("src", "dst", retry_count=3)
            assert result.success is True
            assert call_count == 2

    @pytest.mark.asyncio
    async def test_total_attempt_timeout_not_per_line(self):
        """SYNC_TIMEOUT bounds the whole attempt, not a single readline.

        Regression test: the old implementation applied SYNC_TIMEOUT to every
        proc.stdout.readline() call, so an attempt that kept emitting a line
        just within the budget could run forever. Here each line arrives in
        0.05s (well under SYNC_TIMEOUT=0.1) but the attempt as a whole needs
        0.25s, so only the *total* timeout can and must fire.
        """
        lines = [b"line-1\n", b"line-2\n", b"line-3\n", b"line-4\n", b""]

        async def _slow_readline():
            await asyncio.sleep(0.05)  # individually well within the budget
            return lines.pop(0) if lines else b""

        mock_proc = MagicMock()
        mock_proc.stdout = MagicMock()
        mock_proc.stdout.readline = _slow_readline
        mock_proc.returncode = 0
        mock_proc.pid = 1 << 30
        mock_proc.kill = MagicMock()
        mock_proc.wait = AsyncMock(return_value=None)

        with patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("asyncio.create_subprocess_exec", return_value=mock_proc), \
             patch("app.sync_engine.settings.SYNC_TIMEOUT", 0.1):
            result = await sync_image("src", "dst", retry_count=1)

        assert result.success is False
        assert "timed out" in result.error
        assert "total" in result.error
        mock_proc.kill.assert_called()

    @pytest.mark.asyncio
    async def test_sync_inactivity_timeout(self):
        """Inactivity timeout kills the attempt when no line arrives in time.

        Disabled by default (SYNC_INACTIVITY_TIMEOUT=0); here it is enabled
        and must produce a distinct error message, different from the total
        attempt timeout.
        """

        async def _hang(*_args, **_kwargs):
            await asyncio.sleep(0.5)  # far longer than the inactivity budget

        mock_proc = MagicMock()
        mock_proc.stdout = MagicMock()
        mock_proc.stdout.readline = _hang
        mock_proc.pid = 1 << 30
        mock_proc.kill = MagicMock()
        mock_proc.wait = AsyncMock(return_value=None)

        with patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("asyncio.create_subprocess_exec", return_value=mock_proc), \
             patch("app.sync_engine.settings.SYNC_TIMEOUT", 3600), \
             patch("app.sync_engine.settings.SYNC_INACTIVITY_TIMEOUT", 0.05):
            result = await sync_image("src", "dst", retry_count=1)

        assert result.success is False
        assert "inactivity" in result.error.lower()
        mock_proc.kill.assert_called()

    @pytest.mark.asyncio
    async def test_inactivity_timeout_disabled_by_default(self):
        """With SYNC_INACTIVITY_TIMEOUT=0 there is no per-line timeout.

        A readline that waits longer than SYNC_TIMEOUT per call... does not
        matter: with inactivity disabled the read loop has no per-line cap,
        so a single long-silent read (0.3s) followed by a clean EOF finishes
        the attempt normally even though it exceeds a 0.05s hypothetical
        inactivity budget.
        """
        lines = [b"slow first line\n", b""]

        async def _first_line_slow():
            await asyncio.sleep(0.3)
            return lines.pop(0) if lines else b""

        mock_proc = MagicMock()
        mock_proc.stdout = MagicMock()
        mock_proc.stdout.readline = _first_line_slow
        mock_proc.returncode = 0
        mock_proc.pid = 1 << 30
        mock_proc.kill = MagicMock()
        mock_proc.wait = AsyncMock(return_value=None)

        with patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("asyncio.create_subprocess_exec", return_value=mock_proc), \
             patch("app.sync_engine.settings.SYNC_TIMEOUT", 3600), \
             patch("app.sync_engine.settings.SYNC_INACTIVITY_TIMEOUT", 0):
            result = await sync_image("src", "dst", retry_count=1)

        assert result.success is True
        assert "slow first line" in result.output
        mock_proc.kill.assert_not_called()

    @pytest.mark.asyncio
    async def test_subprocess_start_new_session(self):
        """POSIX starts skopeo in its own process group; Windows does not."""
        captured = {}

        async def _fake_exec(*_args, **kwargs):
            captured.update(kwargs)
            return _make_success_proc()

        with patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("asyncio.create_subprocess_exec", side_effect=_fake_exec):
            result = await sync_image("src", "dst", retry_count=1)

        assert result.success is True
        assert captured.get("start_new_session") == (sys.platform != "win32")

    @pytest.mark.asyncio
    async def test_builtin_retry_probe_cached(self):
        """The blocking `skopeo --help` probe runs at most once (module cache).

        The probe used to run on the event loop at the start of every sync;
        it must now be cached and executed off the loop (asyncio.to_thread).
        """
        from app import sync_engine as engine_module

        original_cache = engine_module._builtin_retry_support_cache
        engine_module._builtin_retry_support_cache = None
        try:
            with patch(
                "app.sync_engine._check_skopeo_builtin_retry_support",
                return_value=True,
            ) as probe:
                assert await engine_module._get_builtin_retry_support() is True
                assert await engine_module._get_builtin_retry_support() is True
            assert probe.call_count == 1
        finally:
            engine_module._builtin_retry_support_cache = original_cache

    def test_check_skopeo_version_parses_output(self):
        """`skopeo --version` output parses into a bare version string."""
        from app.sync_engine import _check_skopeo_version

        fake = MagicMock()
        fake.stdout = "skopeo version 1.24.1\n"
        fake.stderr = ""
        with patch("app.sync_engine.subprocess.run", return_value=fake):
            assert _check_skopeo_version() == "1.24.1"

    def test_check_skopeo_version_failure_is_unknown(self):
        """A failed probe degrades to 'unknown' instead of raising."""
        from app.sync_engine import _check_skopeo_version

        with patch("app.sync_engine.subprocess.run", side_effect=FileNotFoundError):
            assert _check_skopeo_version() == "unknown"

    @pytest.mark.asyncio
    async def test_skopeo_version_probe_cached(self):
        """The blocking `skopeo --version` probe runs at most once."""
        from app import sync_engine as engine_module

        original_cache = engine_module._skopeo_version_cache
        engine_module._skopeo_version_cache = None
        try:
            with patch(
                "app.sync_engine._check_skopeo_version",
                return_value="1.24.1",
            ) as probe:
                assert await engine_module._get_skopeo_version() == "1.24.1"
                assert await engine_module._get_skopeo_version() == "1.24.1"
            assert probe.call_count == 1
        finally:
            engine_module._skopeo_version_cache = original_cache

    @pytest.mark.asyncio
    async def test_preflight_unauthorized_fails_fast(self):
        """SYNC_PREFLIGHT=1: a dry-run auth failure aborts before any transfer.

        Production failure mode: 25 minutes downloading a 1.4 GB blob, then
        `unauthorized` at the push phase. With preflight the same problem is
        detected in seconds and the real copy never starts.
        """
        call_count = 0

        async def _fake_exec(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            is_preflight = any(a == "--dry-run" for a in args)
            mock_stdout = AsyncMock()
            mock_stdout.readline = AsyncMock(side_effect=[
                b"unauthorized: unauthorized to access repository\n", b"",
            ])
            p = MagicMock()
            p.returncode = 1 if is_preflight else 0
            p.stdout = mock_stdout
            p.communicate = AsyncMock(return_value=(
                b"unauthorized: unauthorized to access repository\n", b"",
            ))
            p.pid = 1 << 30
            p.wait = AsyncMock(return_value=None)
            return p

        with patch("app.sync_engine.settings.SYNC_PREFLIGHT", True), \
             patch("app.sync_engine.settings.SYNC_PREFLIGHT_TIMEOUT", 5), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.sync_engine._dry_run_support_cache", True), \
             patch("asyncio.create_subprocess_exec", side_effect=_fake_exec):
            result = await sync_image("src", "dst", retry_count=3)

        assert result.success is False
        assert "preflight" in result.error
        assert "unauthorized" in result.error
        assert "鉴权失败" in result.error  # classified guidance appended
        assert call_count == 1  # dry-run only — the real copy never started

    @pytest.mark.asyncio
    async def test_preflight_ok_then_copy(self):
        """A passing preflight proceeds to the real copy (2 subprocess calls)."""
        calls: list[list] = []

        async def _fake_exec(*args, **kwargs):
            calls.append(list(args))
            if any(a == "--dry-run" for a in args):
                mock_stdout = AsyncMock()
                mock_stdout.readline = AsyncMock(side_effect=[b"OK\n", b""])
                p = MagicMock()
                p.returncode = 0
                p.stdout = mock_stdout
                p.communicate = AsyncMock(return_value=(b"OK\n", b""))
                p.pid = 1 << 30
                p.wait = AsyncMock(return_value=None)
                return p
            return _make_success_proc()

        with patch("app.sync_engine.settings.SYNC_PREFLIGHT", True), \
             patch("app.sync_engine.settings.SYNC_PREFLIGHT_TIMEOUT", 5), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.sync_engine._dry_run_support_cache", True), \
             patch("asyncio.create_subprocess_exec", side_effect=_fake_exec):
            result = await sync_image("src", "dst", retry_count=1)

        assert result.success is True
        assert len(calls) == 2
        assert "--dry-run" in calls[0]      # preflight first
        assert "--dry-run" not in calls[1]  # then the real copy

    @pytest.mark.asyncio
    async def test_preflight_disabled_runs_no_dry_run(self):
        """SYNC_PREFLIGHT=0 (also the test-suite default): no dry-run call."""
        calls: list[list] = []

        async def _fake_exec(*args, **kwargs):
            calls.append(list(args))
            return _make_success_proc()

        with patch("app.sync_engine.settings.SYNC_PREFLIGHT", False), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.sync_engine._dry_run_support_cache", True), \
             patch("asyncio.create_subprocess_exec", side_effect=_fake_exec):
            result = await sync_image("src", "dst", retry_count=1)

        assert result.success is True
        assert len(calls) == 1
        assert "--dry-run" not in calls[0]

    @pytest.mark.asyncio
    async def test_preflight_timeout_continues(self):
        """A preflight that exceeds its budget is killed; the sync continues."""
        calls: list[list] = []

        async def _fake_exec(*args, **kwargs):
            calls.append(list(args))
            if any(a == "--dry-run" for a in args):
                p = MagicMock()
                p.stdout = MagicMock()

                async def _hang(*_a, **_kw):
                    await asyncio.sleep(0.5)

                p.stdout.readline = _hang
                p.communicate = _hang
                p.pid = 1 << 30
                p.kill = MagicMock()
                p.wait = AsyncMock(return_value=None)
                return p
            return _make_success_proc()

        with patch("app.sync_engine.settings.SYNC_PREFLIGHT", True), \
             patch("app.sync_engine.settings.SYNC_PREFLIGHT_TIMEOUT", 1), \
             patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.sync_engine._dry_run_support_cache", True), \
             patch("asyncio.create_subprocess_exec", side_effect=_fake_exec):
            result = await sync_image("src", "dst", retry_count=1)

        assert result.success is True
        assert len(calls) == 2

    def test_classify_sync_error(self):
        from app.sync_engine import _classify_sync_error

        out = _classify_sync_error(
            "uploading layer chunked: unauthorized: unauthorized to access repository"
        )
        assert "鉴权失败" in out
        assert "小镜像" in out
        forbidden = _classify_sync_error("denied: no push permission")
        assert "推送权限" in forbidden
        plain = _classify_sync_error("some transient network error")
        assert plain == "some transient network error"


class TestSyncResult:
    """Validate SyncResult dataclass."""

    def test_dataclass_fields(self):
        result = SyncResult(
            success=True,
            output="ok",
            error="",
            started_at=datetime.utcnow(),
            finished_at=datetime.utcnow(),
        )
        assert result.success is True
        assert isinstance(result.started_at, datetime)
