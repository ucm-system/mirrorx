"""Tests for the registry discovery layer (list_tags / Quay API / _catalog)."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.features.sync.discovery import (
    DiscoveryError,
    parse_repo_ref,
    is_quay_host,
    list_tags,
    list_repositories,
)


class TestParseRepoRef:
    def test_full_host(self):
        assert parse_repo_ref("quay.io/ascend/vllm-ascend") == ("quay.io", "ascend/vllm-ascend")

    def test_host_with_port(self):
        assert parse_repo_ref("registry.example.com:5000/team/app") == ("registry.example.com:5000", "team/app")

    def test_docker_io_defaults(self):
        assert parse_repo_ref("library/nginx") == ("docker.io", "library/nginx")

    def test_empty_raises(self):
        with pytest.raises(DiscoveryError):
            parse_repo_ref("  ")

    def test_strips_slashes(self):
        assert parse_repo_ref("/quay.io/ascend/") == ("quay.io", "ascend")


class TestIsQuayHost:
    def test_quay_io(self):
        assert is_quay_host("quay.io") is True

    def test_subdomain(self):
        assert is_quay_host("quay.enterprise.example.com") is False
        assert is_quay_host("registry.quay.io") is True

    def test_harbor(self):
        assert is_quay_host("harbor.example.com") is False


def _fake_proc(returncode, out: bytes):
    proc = MagicMock()
    proc.returncode = returncode
    proc.communicate = AsyncMock(return_value=(out, b""))
    proc.kill = MagicMock()
    return proc


class TestListTags:
    def test_plain_line_output(self):
        with patch("app.features.sync.discovery.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.features.sync.discovery.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=_fake_proc(0, b"latest\nv1.0\n v2.0 \n"))) as m:
            tags = asyncio.run(list_tags("quay.io/ascend/vllm-ascend"))
            assert tags == ["latest", "v1.0", "v2.0"]
            # skopeo list-tags <docker://ref> [--authfile=...]
            cmd = m.await_args.args
            assert list(cmd[:2]) == ["skopeo", "list-tags"]
            assert cmd[-1] == "docker://quay.io/ascend/vllm-ascend"

    def test_json_output(self):
        out = b'{"RepoTags": [], "tags": ["a", "b"]}'
        with patch("app.features.sync.discovery.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.features.sync.discovery.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=_fake_proc(0, out))):
            tags = asyncio.run(list_tags("quay.io/ascend/vllm-ascend"))
            assert tags == ["a", "b"]

    def test_json_output_capitalized_tags(self):
        # skopeo 1.13 emits "Tags" (capitalized)
        out = b'{"Repository": "ascend/vllm-ascend", "Tags": ["v2", "v3", "v1"]}'
        with patch("app.features.sync.discovery.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.features.sync.discovery.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=_fake_proc(0, out))):
            tags = asyncio.run(list_tags("localhost:5001/ascend/vllm-ascend", tls_verify=False))
            assert tags == ["v2", "v3", "v1"]

    def test_tls_verify_flag_added(self):
        with patch("app.features.sync.discovery.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.features.sync.discovery.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=_fake_proc(0, b"latest"))) as m:
            asyncio.run(list_tags("localhost:5001/ascend/img", tls_verify=False))
            cmd = m.await_args.args
            assert "--tls-verify=false" in cmd

    def test_empty_output(self):
        with patch("app.features.sync.discovery.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.features.sync.discovery.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=_fake_proc(0, b""))):
            assert asyncio.run(list_tags("quay.io/ascend/vllm-ascend")) == []

    def test_skopeo_missing(self):
        with patch("app.features.sync.discovery.shutil.which", return_value=None):
            with pytest.raises(DiscoveryError, match="skopeo not found"):
                asyncio.run(list_tags("quay.io/ascend/vllm-ascend"))

    def test_nonzero_exit(self):
        with patch("app.features.sync.discovery.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.features.sync.discovery.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=_fake_proc(1, b"FATAL: unauthorized"))):
            with pytest.raises(DiscoveryError, match="unauthorized"):
                asyncio.run(list_tags("quay.io/ascend/vllm-ascend"))


class TestListRepositories:
    def test_quay_api_pagination(self):
        pages = [
            {"repositories": [{"name": "ascend/a"}, {"name": "ascend/b"}], "has_more": True, "page": 1},
            {"repositories": [{"name": "ascend/c"}], "has_more": False, "page": 2},
        ]
        with patch("app.features.sync.discovery._fetch_json",
                   new=AsyncMock(side_effect=pages)) as fetch:
            repos = asyncio.run(list_repositories("quay.io/ascend"))
            assert repos == ["quay.io/ascend/a", "quay.io/ascend/b", "quay.io/ascend/c"]
            assert fetch.await_count == 2
            assert "namespace=ascend" in fetch.await_args.args[0]

    def test_catalog_prefix_filter(self):
        with patch("app.features.sync.discovery._list_catalog_repositories",
                   new=AsyncMock(return_value=["team/app", "team/app2", "other/app"])):
            repos = asyncio.run(list_repositories("harbor.example.com/team"))
            assert repos == ["harbor.example.com/team/app", "harbor.example.com/team/app2"]

    def test_quay_failure_raises(self):
        from app.features.sync import discovery as d
        with patch.object(d, "_fetch_json", new=AsyncMock(side_effect=DiscoveryError("requires authentication"))):
            with pytest.raises(DiscoveryError, match="requires authentication"):
                asyncio.run(list_repositories("quay.io/ascend"))