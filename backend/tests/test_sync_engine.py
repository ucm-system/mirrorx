"""Tests for sync_engine.py -- skopeo subprocess wrapper."""

import asyncio
import os
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.sync_engine import (
    SyncResult,
    _build_env,
    _build_skopeo_command,
    sync_image,
)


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
        """Returns failure on asyncio.TimeoutError."""
        mock_stdout = AsyncMock()
        mock_stdout.readline = AsyncMock(side_effect=asyncio.TimeoutError())
        mock_proc = MagicMock()
        mock_proc.stdout = mock_stdout
        mock_proc.kill = MagicMock()
        mock_proc.wait = AsyncMock(return_value=None)

        with patch("app.sync_engine.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("asyncio.create_subprocess_exec", return_value=mock_proc), \
             patch("app.sync_engine.settings.SYNC_TIMEOUT", 1):
            result = await sync_image("src", "dst", retry_count=1)
            assert result.success is False
            assert "timed out" in result.error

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
