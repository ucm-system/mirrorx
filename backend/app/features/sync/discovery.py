"""Registry discovery: list tags of an image repo, or repos under a namespace.

Supports three sources:
- `skopeo list-tags` for tags of a single image (works for any registry,
  uses the configured authfile when present).
- Quay Registry API v1 (`/api/v1/find/repositories`) for namespaces hosted
  on quay.io or other Quay deployments.
- The standard Docker Registry v2 `/_catalog` endpoint for other registries
  (Harbor, self-hosted...). Uses Basic auth from the skopeo authfile when
  the registry is listed there; anonymous otherwise.
"""

import asyncio
import base64
import json
import logging
import os
import re
import shutil
from typing import Optional

import aiohttp

from app.config import settings

logger = logging.getLogger(__name__)


class DiscoveryError(Exception):
    """Raised when a registry cannot be discovered (unsupported/auth failure)."""


_QUAY_HOST_RE = re.compile(r"(^|\.)quay\.io$")


def parse_repo_ref(repo_ref: str) -> tuple[str, str]:
    """Split 'quay.io/ascend/vllm-ascend' into (registry_host, repo_path).

    A leading path component that contains '.' or ':' (or is 'localhost')
    is treated as the registry host; otherwise docker.io is assumed.
    """
    repo_ref = repo_ref.strip().strip("/")
    if not repo_ref:
        raise DiscoveryError("empty repository reference")
    parts = repo_ref.split("/")
    first = parts[0]
    if len(parts) > 1 and ("." in first or ":" in first or first == "localhost"):
        return first, "/".join(parts[1:])
    return "docker.io", repo_ref


def is_quay_host(host: str) -> bool:
    """True for quay.io and *.quay.io deployments."""
    return bool(_QUAY_HOST_RE.search(host))


def _auth_for_registry(host: str) -> Optional[str]:
    """Return an Authorization header value for a registry from the authfile.

    Reads the docker-style auth.json (same file skopeo uses). Returns the
    encoded Basic credentials when the host is listed, else None.
    """
    authfile = settings.REGISTRY_AUTH_FILE
    if not authfile or not os.path.isfile(authfile):
        return None
    try:
        with open(authfile, encoding="utf-8") as f:
            data = json.load(f)
        entry = data.get("auths", {}).get(host)
        if entry and entry.get("auth"):
            return f"Basic {entry['auth']}"
    except Exception:
        logger.exception("Failed to read authfile %s", authfile)
    return None


async def list_tags(repo_ref: str, tls_verify: bool = True) -> list[str]:
    """List all tags of an image repository via `skopeo list-tags`.

    Raises DiscoveryError when skopeo is unavailable or the listing fails.
    Pass tls_verify=False for HTTP/insecure registries.
    """
    if not shutil.which(settings.SKOPEO_PATH):
        raise DiscoveryError(f"skopeo not found at '{settings.SKOPEO_PATH}'")

    cmd = [settings.SKOPEO_PATH]
    if settings.SKOPEO_DEBUG:
        cmd.append("--debug")  # global flag, must precede the subcommand
    cmd.append("list-tags")
    if os.path.isfile(settings.REGISTRY_AUTH_FILE):
        cmd.append(f"--authfile={settings.REGISTRY_AUTH_FILE}")
    if not tls_verify:
        cmd.append("--tls-verify=false")
    cmd.append(f"docker://{repo_ref}")

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), 60)
        except asyncio.TimeoutError:
            proc.kill()
            raise DiscoveryError(f"skopeo list-tags timed out for {repo_ref}")
        except asyncio.CancelledError:
            proc.kill()
            raise
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        raise DiscoveryError(f"skopeo list-tags failed to run for {repo_ref}: {exc}") from exc

    text = out.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        raise DiscoveryError(f"skopeo list-tags failed for {repo_ref}: {text[:300] or 'unknown error'}")

    if not text:
        return []
    # Some skopeo versions print a plain tag per line; newer ones print JSON.
    if text.lstrip().startswith("{"):
        try:
            data = json.loads(text)
            # skopeo uses "Tags" (capitalized); accept both just in case.
            tags = data.get("Tags") or data.get("tags") or []
            return [str(t) for t in tags]
        except json.JSONDecodeError:
            pass
    return [line.strip() for line in text.splitlines() if line.strip()]


async def _fetch_json(url: str, auth_header: Optional[str] = None) -> dict:
    """GET a JSON URL with a timeout; raises DiscoveryError on failure."""
    headers = {"Accept": "application/json"}
    if auth_header:
        headers["Authorization"] = auth_header
    timeout = aiohttp.ClientTimeout(total=30)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, headers=headers) as resp:
                if resp.status in (401, 403):
                    raise DiscoveryError(f"registry {url} requires authentication")
                if resp.status != 200:
                    raise DiscoveryError(f"registry {url} returned HTTP {resp.status}")
                return await resp.json()
    except DiscoveryError:
        raise
    except Exception as exc:
        raise DiscoveryError(f"failed to query {url}: {exc}") from exc


async def _list_quay_repositories(host: str, namespace: str) -> list[str]:
    """List repository names under a namespace via the Quay API v1 (paginated)."""
    from urllib.parse import quote

    repositories: list[str] = []
    page = 1
    auth_header = _auth_for_registry(host)
    while True:
        url = (
            f"https://{host}/api/v1/find/repositories"
            f"?namespace={quote(namespace)}&public=true&page={page}&page_size=100"
        )
        data = await _fetch_json(url, auth_header)
        for repo in data.get("repositories", []):
            name = repo.get("name") or repo.get("namespace")
            if name:
                repositories.append(name)
        if not data.get("has_more") or not data.get("repositories"):
            break
        page = data.get("page", page) + 1
    return repositories


def _next_catalog_url(link_header: str, base_url: str) -> Optional[str]:
    """Extract the rel='next' URL from a registry Link header (may be relative)."""
    for part in link_header.split(","):
        m = re.match(r"<([^>]+)>\s*;\s*rel=\"?next\"?", part.strip())
        if m:
            url = m.group(1)
            if url.startswith("/"):
                from urllib.parse import urlsplit, urlunsplit
                parts = urlsplit(base_url)
                return urlunsplit((parts.scheme, parts.netloc, url, "", ""))
            return url
    return None


async def _list_catalog_repositories(host: str, tls_verify: bool = True) -> list[str]:
    """List all repositories via the Registry v2 _catalog endpoint (paginated)."""
    scheme = "http" if not tls_verify else "https"
    repositories: list[str] = []
    url = f"{scheme}://{host}/v2/_catalog?n=1000"
    auth_header = _auth_for_registry(host)
    timeout = aiohttp.ClientTimeout(total=30)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            while url:
                headers = {"Accept": "application/json"}
                if auth_header:
                    headers["Authorization"] = auth_header
                async with session.get(url, headers=headers) as resp:
                    if resp.status in (401, 403):
                        raise DiscoveryError(
                            f"registry {host} requires authentication for repository listing "
                            "(_catalog). Add credentials to REGISTRY_AUTH_FILE or use an "
                            "image-scoped sync instead."
                        )
                    if resp.status != 200:
                        raise DiscoveryError(f"registry {host} _catalog returned HTTP {resp.status}")
                    data = await resp.json()
                    repositories.extend(data.get("repositories", []) or [])
                    url = _next_catalog_url(resp.headers.get("Link", ""), url) if resp.headers.get("Link") else None
    except DiscoveryError:
        raise
    except Exception as exc:
        raise DiscoveryError(f"failed to list repositories on {host}: {exc}") from exc
    return repositories


async def list_repositories(namespace_ref: str, tls_verify: bool = True) -> list[str]:
    """List full repo references under a namespace (prefix match on path).

    `namespace_ref` may be 'quay.io/ascend' or 'registry.example.com/team/proj'.
    Returns repo references including the registry host, e.g.
    'quay.io/ascend/vllm-ascend'.
    """
    host, path = parse_repo_ref(namespace_ref)
    if is_quay_host(host):
        repos = await _list_quay_repositories(host, path)
        return [f"{host}/{name}" for name in repos]
    return [f"{host}/{name}" for name in await _list_catalog_repositories(host, tls_verify)
            if name == path or name.startswith(path + "/")]