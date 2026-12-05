"""Skopeo-based container image sync engine.

Executes `skopeo copy` commands with proxy support, retry logic,
and real-time output capture. Daemonless by default -- no docker daemon required.

Enhanced with:
- Architecture detection and warning (skopeo 1.17+)
- Built-in retry via --retry-times/--retry-delay
- Parallel layer copying via --image-parallel-copies

Timeout semantics (see settings.SYNC_TIMEOUT / SYNC_INACTIVITY_TIMEOUT):
- SYNC_TIMEOUT bounds a single *attempt* as a whole (reading output + waiting
  for the process to exit), so a slow registry link cannot monopolize a
  concurrency slot far beyond the configured budget.
- SYNC_INACTIVITY_TIMEOUT (0 = disabled, the default) optionally bounds the
  silence between two output lines. It is off by default because a slow link
  legitimately stays quiet for long stretches while transferring a large
  layer - killing on inactivity would break those transfers.
- The subprocess is started with start_new_session=True on POSIX so timeouts
  and cancellations can kill the whole process group (skopeo may spawn
  helpers); on Windows proc.kill() is used.
"""

import asyncio
import json
import logging
import os
import random
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from app.config import settings

logger = logging.getLogger(__name__)

# POSIX: run skopeo in its own session so the whole process group can be
# killed on timeout/cancellation. Windows does not support start_new_session.
_START_NEW_SESSION = sys.platform != "win32"

# Cached result of the (blocking) `skopeo --help` capability probe.
# None means "not probed yet"; the binary does not change at runtime.
_builtin_retry_support_cache: bool | None = None

# Cached skopeo version string (e.g. "1.24.1"), probed at most once via
# `skopeo --version` in a worker thread; surfaced in /api/ready and the
# startup log. "unknown" when the probe fails.
_skopeo_version_cache: str | None = None

# Cached result of the `--dry-run` capability probe (skopeo 1.13+).
_dry_run_support_cache: bool | None = None


class _AttemptInactivityTimeout(Exception):
    """Raised when no new output line arrives within SYNC_INACTIVITY_TIMEOUT.

    A dedicated exception (instead of asyncio.TimeoutError) so the caller can
    unambiguously distinguish an inactivity timeout from the total attempt
    timeout on every supported Python version.
    """


@dataclass
class SyncResult:
    """Result of a single sync operation."""
    success: bool
    output: str
    error: str
    started_at: datetime
    finished_at: datetime


def _build_skopeo_command(
    source: str,
    target: str,
    src_tls_verify: bool = True,
    dest_tls_verify: bool = True,
    use_builtin_retry: bool = True,
) -> list[str]:
    """Build the skopeo copy command with appropriate flags.

    Includes built-in retry (skopeo 1.17+) and parallel layer copying.
    Falls back to application-level retry if skopeo doesn't support built-in retry.
    """
    cmd = [settings.SKOPEO_PATH]
    # --debug is a GLOBAL flag in skopeo and must precede the subcommand.
    if settings.SKOPEO_DEBUG:
        cmd.append("--debug")
    cmd.extend([
        "copy",
        "--all",                       # multi-arch: copy all manifests
    ])

    # Per-registry egress (multi-NIC hosts): route source/destination traffic
    # through different proxies via skopeo's native flags. skopeo 1.14+.
    if settings.SKOPEO_SRC_PROXY:
        cmd.append(f"--src-proxy={settings.SKOPEO_SRC_PROXY}")
    if settings.SKOPEO_DEST_PROXY:
        cmd.append(f"--dest-proxy={settings.SKOPEO_DEST_PROXY}")

    # Built-in retry (skopeo 1.17+)
    if use_builtin_retry and settings.DEFAULT_RETRY_COUNT > 0:
        cmd.extend([
            "--retry-times", str(settings.DEFAULT_RETRY_COUNT),
            "--retry-delay", "10s",
        ])

    # Parallel layer copying (skopeo 1.17+)
    if use_builtin_retry and settings.IMAGE_PARALLEL_COPIES > 0:
        cmd.extend(["--image-parallel-copies", str(settings.IMAGE_PARALLEL_COPIES)])

    # TLS verification flags
    if not src_tls_verify:
        cmd.append("--src-tls-verify=false")
    if not dest_tls_verify:
        cmd.append("--dest-tls-verify=false")

    # Use registry auth file if it exists
    if os.path.isfile(settings.REGISTRY_AUTH_FILE):
        cmd.append(f"--authfile={settings.REGISTRY_AUTH_FILE}")

    cmd.extend([
        f"docker://{source}",
        f"docker://{target}",
    ])

    return cmd


# Total budget of one `skopeo inspect` probe. Metadata is a nice-to-have for
# the progress UI; a slow registry must never delay the sync start materially.
_INSPECT_TIMEOUT = 30


async def _run_inspect(args: list[str], image_ref: str, tls_verify: bool) -> dict | None:
    """Run one `skopeo inspect` variant and parse its JSON output.

    Mirrors the discovery.list_tags subprocess pattern: stderr merged into
    stdout, total timeout, process killed on timeout/cancellation. Returns
    None instead of raising — metadata is best-effort.
    """
    cmd = [settings.SKOPEO_PATH]
    # --debug is a GLOBAL flag in skopeo and must precede the subcommand.
    if settings.SKOPEO_DEBUG:
        cmd.append("--debug")
    cmd.extend(args)
    if os.path.isfile(settings.REGISTRY_AUTH_FILE):
        cmd.append(f"--authfile={settings.REGISTRY_AUTH_FILE}")
    if not tls_verify:
        cmd.append("--tls-verify=false")
    cmd.append(f"docker://{image_ref}")

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=_START_NEW_SESSION,
        )
    except Exception as exc:
        logger.debug("skopeo inspect failed to start for %s: %s", image_ref, exc)
        return None

    try:
        out, _ = await asyncio.wait_for(proc.communicate(), _INSPECT_TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        logger.debug("skopeo inspect timed out for %s", image_ref)
        return None
    except asyncio.CancelledError:
        proc.kill()
        raise

    if proc.returncode != 0:
        text = out.decode("utf-8", errors="replace").strip()
        logger.debug("skopeo inspect failed for %s: %s", image_ref, text[:200])
        return None
    try:
        return json.loads(out.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        logger.debug("skopeo inspect returned non-JSON output for %s", image_ref)
        return None


def _strip_tag(image_ref: str) -> str:
    """Return the reference without its tag: ``name[:tag]`` → ``name``.

    ``containers/image`` rejects references that carry BOTH a tag and a
    digest ("Docker references with both a tag and digest are currently
    unsupported"), so digest-based child fetches must use the bare repo name.
    The registry host (first segment containing '.', ':' or 'localhost') is
    preserved, including its port.
    """
    ref = image_ref.split("@", 1)[0]  # drop any existing digest
    parts = ref.split("/")
    if len(parts) >= 2 and ("." in parts[0] or ":" in parts[0] or parts[0] == "localhost"):
        host, path = parts[0], "/".join(parts[1:])
    else:
        host, path = "", ref
    if ":" in path:
        path = path.rsplit(":", 1)[0]
    return f"{host}/{path}" if host else path


async def inspect_image_metadata(image_ref: str, *, tls_verify: bool = True) -> dict | None:
    """Best-effort source-image metadata probe for the progress UI.

    `skopeo inspect` → ``Layers`` count, ``LayersData[].size`` and
    ``Architecture``/``Os`` of the default manifest.
    `skopeo inspect --raw` → platform list of all child manifests. Because
    ``skopeo copy --all`` replicates EVERY platform, each child manifest is
    also fetched (raw JSON, lowercase per-layer ``size``) and the layer count
    plus byte size are summed across platforms to match the real work.

    Returns ``{"layers_total", "size_bytes", "architectures"}`` or ``None``
    when anything fails (skopeo missing, timeout, auth error, non-JSON
    output). Callers must degrade gracefully — this never blocks the sync.

    Note: ``--src-proxy`` is a copy-only flag, so inspect traffic follows the
    process environment (HTTP(S)_PROXY), not the per-registry egress routing.
    """
    if not shutil.which(settings.SKOPEO_PATH):
        logger.debug("skopeo inspect skipped: binary not found at '%s'", settings.SKOPEO_PATH)
        return None

    info = await _run_inspect(["inspect"], image_ref, tls_verify)
    if not isinstance(info, dict):
        return None

    layers_data = info.get("LayersData") or []
    layers_total = len(layers_data) or len(info.get("Layers") or [])
    # skopeo serializes Go struct fields capitalized ("Size"); older builds
    # may use lowercase. Accept both.
    size_bytes = sum(
        int(layer.get("Size") or layer.get("size") or 0)
        for layer in layers_data
        if isinstance(layer, dict)
    )
    # digest -> size, feeds the download-rate estimate (output blob lines
    # carry digests; joining with this map yields per-layer bytes).
    blob_sizes: dict[str, int] = {
        str(layer["Digest"]): int(layer.get("Size") or layer.get("size") or 0)
        for layer in layers_data
        if isinstance(layer, dict) and layer.get("Digest")
    }

    architectures: list[str] = []
    child_manifests: list[str] = []
    raw = await _run_inspect(["inspect", "--raw"], image_ref, tls_verify)
    if isinstance(raw, dict):
        for manifest in raw.get("manifests") or []:
            # copy --all copies EVERY manifest in the index, including
            # signature/attestation entries (unknown/unknown) — all of them
            # carry blobs and belong in the progress denominator.
            if manifest.get("digest"):
                child_manifests.append(manifest["digest"])
            platform = manifest.get("platform") or {}
            arch = platform.get("architecture")
            if not arch or arch == "unknown":
                continue
            ref = f"{platform.get('os', 'unknown')}/{arch}"
            if platform.get("variant"):
                ref = f"{ref}/{platform['variant']}"
            architectures.append(ref)

    if not architectures:
        arch = info.get("Architecture")
        if arch:
            architectures.append(f"{info.get('Os') or 'unknown'}/{arch}")

    # copy --all replicates EVERY platform in the index, so the progress
    # denominator (layer count) and size must sum all child manifests —
    # using only the default variant would saturate percent at roughly
    # 1/N of the real work. Fetch each child manifest (raw JSON carries
    # lowercase per-layer "size") and aggregate. Bound the fetch count;
    # on any failure fall back to the default-variant totals.
    if 0 < len(child_manifests) <= 24:
        summed_layers = 0
        summed_size = 0
        all_children_ok = True
        repo_name = _strip_tag(image_ref)
        for digest in child_manifests:
            child = await _run_inspect(
                ["inspect", "--raw"],
                f"{repo_name}@{digest}",
                tls_verify,
            )
            if isinstance(child, dict) and child.get("layers"):
                summed_layers += len(child["layers"])
                summed_size += sum(
                    int(layer.get("size") or layer.get("Size") or 0)
                    for layer in child["layers"]
                    if isinstance(layer, dict)
                )
                for layer in child["layers"]:
                    if isinstance(layer, dict) and layer.get("digest"):
                        blob_sizes[str(layer["digest"])] = int(
                            layer.get("size") or layer.get("Size") or 0
                        )
            else:
                all_children_ok = False
        if all_children_ok:
            layers_total = summed_layers
            size_bytes = summed_size
        else:
            logger.debug("Child manifest fetch incomplete for %s; using default-variant totals", image_ref)

    if layers_total == 0 and not architectures:
        return None
    return {
        "layers_total": layers_total,
        "size_bytes": size_bytes,
        "architectures": architectures,
        # digest -> layer size (bytes), for download-rate estimation
        "blob_sizes": blob_sizes,
    }


def _check_skopeo_builtin_retry_support() -> bool:
    """Check if skopeo supports --retry-times flag (version 1.15+).

    Blocking (subprocess.run with timeout). Callers on the event loop must go
    through _get_builtin_retry_support(), which runs this in a worker thread
    and caches the result for the process lifetime.

    Returns:
        True if skopeo supports built-in retry, False otherwise.
    """
    try:
        result = subprocess.run(
            [settings.SKOPEO_PATH, "--help"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return "--retry-times" in result.stdout or "--retry-times" in result.stderr
    except Exception:
        logger.warning("Could not determine skopeo version, assuming no built-in retry support")
        return False


async def _get_builtin_retry_support() -> bool:
    """Return whether skopeo supports --retry-times, probing at most once.

    The probe runs blocking subprocess.run(), which previously executed
    directly on the event loop at the start of *every* sync and could stall
    all HTTP traffic (including /health) for up to 5 seconds. It now runs in
    a worker thread via asyncio.to_thread and is cached at module level.
    """
    global _builtin_retry_support_cache
    if _builtin_retry_support_cache is None:
        # Worst case two concurrent syncs probe redundantly (no lock); the
        # result is identical either way.
        _builtin_retry_support_cache = await asyncio.to_thread(
            _check_skopeo_builtin_retry_support
        )
    return _builtin_retry_support_cache


def _check_skopeo_version() -> str:
    """Blocking `skopeo --version` probe. Returns e.g. "1.24.1" or "unknown".

    Callers on the event loop must go through _get_skopeo_version(), which
    runs this in a worker thread and caches the result for the process
    lifetime.
    """
    try:
        result = subprocess.run(
            [settings.SKOPEO_PATH, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        text = (result.stdout or result.stderr or "").strip()
        m = re.search(r"version\s+(\S+)", text)
        if m:
            return m.group(1)
        # Unexpected output format: keep the first line for diagnostics.
        return text.splitlines()[0][:64] if text else "unknown"
    except Exception:
        logger.warning("Could not determine skopeo version")
        return "unknown"


async def _get_skopeo_version() -> str:
    """Return the skopeo version, probing at most once (module cache).

    The probe runs blocking subprocess.run() via asyncio.to_thread so the
    event loop is never blocked. The value is surfaced in the startup log
    and in GET /api/ready (checks.skopeo.version).
    """
    global _skopeo_version_cache
    if _skopeo_version_cache is None:
        _skopeo_version_cache = await asyncio.to_thread(_check_skopeo_version)
        logger.info("skopeo version: %s", _skopeo_version_cache)
    return _skopeo_version_cache


async def _get_dry_run_support() -> bool:
    """Return whether skopeo supports `copy --dry-run` (1.13+), probed once."""
    global _dry_run_support_cache
    if _dry_run_support_cache is None:
        _dry_run_support_cache = await asyncio.to_thread(_check_skopeo_dry_run_support)
    return _dry_run_support_cache


def _check_skopeo_dry_run_support() -> bool:
    try:
        result = subprocess.run(
            [settings.SKOPEO_PATH, "--help"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return "--dry-run" in result.stdout or "--dry-run" in result.stderr
    except Exception:
        logger.warning("Could not determine skopeo --dry-run support")
        return False


def _kill_process_tree(proc: asyncio.subprocess.Process) -> None:
    """Kill the subprocess, including its whole process group on POSIX.

    The subprocess is started with start_new_session=True on POSIX, making it
    a session leader; os.killpg() therefore takes down skopeo together with
    any helper processes it spawned. On Windows we fall back to proc.kill()
    (TerminateProcess on the single process).
    """
    if _START_NEW_SESSION:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            return
        except (ProcessLookupError, PermissionError, OSError):
            # Process already exited or pgid lookup failed; retry proc.kill().
            pass
    try:
        proc.kill()
    except (ProcessLookupError, OSError):
        pass  # already exited


def _build_env() -> dict[str, str]:
    """Build environment variables for the subprocess.

    Uses the system's existing environment variables (including HTTP_PROXY,
    HTTPS_PROXY, NO_PROXY, etc.). No proxy manipulation is done here.
    In K8s, set proxy env vars on the Deployment.
    """
    return os.environ.copy()


async def _run_attempt_io(
    proc: asyncio.subprocess.Process,
    output_lines: list[str],
    on_output: Callable[[str], None] | None,
    source: str,
) -> None:
    """Read skopeo output until EOF, then wait for the process to exit.

    Enforces the optional per-line inactivity timeout
    (settings.SYNC_INACTIVITY_TIMEOUT, 0 = disabled). The caller wraps this
    coroutine in asyncio.wait_for() with settings.SYNC_TIMEOUT as the *total*
    per-attempt budget (output reading + proc.wait()).

    Lines are appended to `output_lines` in place, so partial output survives
    a timeout-triggered cancellation for diagnostics.

    Raises:
        _AttemptInactivityTimeout: when enabled and no new output line
            arrives within SYNC_INACTIVITY_TIMEOUT seconds.
    """
    while True:
        if settings.SYNC_INACTIVITY_TIMEOUT > 0:
            try:
                line = await asyncio.wait_for(
                    proc.stdout.readline(),
                    timeout=float(settings.SYNC_INACTIVITY_TIMEOUT),
                )
            except asyncio.TimeoutError:
                raise _AttemptInactivityTimeout(
                    f"no output for {settings.SYNC_INACTIVITY_TIMEOUT}s"
                ) from None
        else:
            # No per-line inactivity timeout: a slow link may legitimately
            # stay silent for a long time while transferring a large layer.
            line = await proc.stdout.readline()
        if not line:
            break
        decoded = line.decode("utf-8", errors="replace").rstrip()
        output_lines.append(decoded)
        logger.info("[%s] %s", source, decoded)
        if on_output:
            on_output(decoded)

    await proc.wait()


async def sync_image(
    source: str,
    target: str,
    src_tls_verify: bool = True,
    dest_tls_verify: bool = True,
    retry_count: int = settings.DEFAULT_RETRY_COUNT,
    on_output: Callable[[str], None] | None = None,
) -> SyncResult:
    """Execute a skopeo copy with retry support.

    Uses skopeo 1.17+ built-in retry (--retry-times) if available.
    Application-level retry provides additional resilience for severe network issues.

    Timeout semantics:
    - settings.SYNC_TIMEOUT is the *total* budget of a single attempt
      (reading output + waiting for the process to exit), not a per-line
      timeout. Previously it was applied per readline(), so a slow link
      transferring one large layer with no output could never actually hit
      it, while the app-layer retries (each with 30-60s backoff) monopolized
      a concurrency slot for hours.
    - settings.SYNC_INACTIVITY_TIMEOUT (0 = disabled, the default)
      optionally bounds the silence between two output lines. Disabled by
      default: a slow link legitimately stays silent for long periods.

    Args:
        source: Source image reference (e.g. docker.io/library/nginx:latest)
        target: Target image reference (e.g. harbor.local/library/nginx:latest)
        src_tls_verify: Whether to verify TLS for source registry
        dest_tls_verify: Whether to verify TLS for target registry
        retry_count: Number of application-level retries (wraps skopeo's built-in retry)
        on_output: Optional callback invoked with each output line in real time

    Returns:
        SyncResult with success status, captured output, and error info
    """
    started_at = datetime.now(timezone.utc)

    # Verify skopeo is available
    if not shutil.which(settings.SKOPEO_PATH):
        finished_at = datetime.now(timezone.utc)
        return SyncResult(
            success=False,
            output="",
            error=f"skopeo not found at '{settings.SKOPEO_PATH}'. Ensure it is installed.",
            started_at=started_at,
            finished_at=finished_at,
        )

    # Check if skopeo supports built-in retry (cached; probed off the event loop)
    use_builtin_retry = await _get_builtin_retry_support()

    # Skopeo version: probed once, cached (also surfaced via /api/ready).
    skopeo_version = await _get_skopeo_version()

    if settings.SKOPEO_DEBUG:
        logger.info("skopeo --debug enabled: per-request traces will be captured")
    logger.info(
        "Starting sync: %s -> %s (skopeo %s, app-retries=%d, builtin=%s)",
        source, target, skopeo_version, retry_count, use_builtin_retry,
    )
    cmd = _build_skopeo_command(source, target, src_tls_verify, dest_tls_verify, use_builtin_retry)
    env = _build_env()
    logger.debug("Command: %s", " ".join(cmd))

    # ── Pre-flight (`copy --dry-run`, skopeo 1.13+) ──────────────
    # Verify source/destination auth and push permission in seconds, BEFORE
    # spending 25+ minutes transferring on a slow link. Real failure mode:
    # "download 1.4 GB for 25 minutes, then die with `unauthorized` at the
    # push phase", and app-level retries repeat the whole transfer.
    if settings.SYNC_PREFLIGHT and await _get_dry_run_support():
        preflight_cmd = list(cmd)
        preflight_cmd.insert(preflight_cmd.index("copy") + 1, "--dry-run")
        preflight_proc = None
        try:
            preflight_proc = await asyncio.create_subprocess_exec(
                *preflight_cmd,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=_START_NEW_SESSION,
            )
            try:
                pre_out, _ = await asyncio.wait_for(
                    preflight_proc.communicate(),
                    timeout=settings.SYNC_PREFLIGHT_TIMEOUT,
                )
            except asyncio.TimeoutError:
                _kill_process_tree(preflight_proc)
                await preflight_proc.wait()
                logger.warning(
                    "Preflight timed out after %ss for %s -> %s; continuing without preflight",
                    settings.SYNC_PREFLIGHT_TIMEOUT, source, target,
                )
            else:
                if preflight_proc.returncode != 0:
                    pre_err = pre_out.decode("utf-8", errors="replace").strip()
                    logger.error(
                        "Preflight failed for %s -> %s: %s",
                        source, target, pre_err[:500],
                    )
                    return SyncResult(
                        success=False,
                        output="",
                        error=_classify_sync_error(
                            f"preflight failed (nothing transferred): {pre_err[:500]}"
                        ),
                        started_at=started_at,
                        finished_at=datetime.now(timezone.utc),
                    )
                logger.info("Preflight OK for %s -> %s", source, target)
        except asyncio.CancelledError:
            if preflight_proc is not None:
                _kill_process_tree(preflight_proc)
            raise
        except Exception as exc:
            # Preflight is an optimization; never let it break the real sync.
            logger.warning("Preflight could not run for %s -> %s: %s", source, target, exc)

    all_output: list[str] = []
    last_error = ""

    # Application-level retry loop
    # If skopeo has built-in retry: longer backoff (network recovery)
    # If no built-in retry: shorter exponential backoff (original behavior)
    for attempt in range(1, retry_count + 1):
        if attempt > 1:
            if use_builtin_retry:
                # Longer backoff when skopeo already retried internally
                backoff = 30 + random.uniform(0, 30)
                logger.warning(
                    "Waiting %.0fs before application retry %d/%d (skopeo already retried internally)",
                    backoff, attempt, retry_count
                )
            else:
                # Exponential backoff for older skopeo (2s, 4s, 8s...)
                backoff = 2 ** (attempt - 1)
                logger.info("Waiting %ds before retry %d/%d", backoff, attempt, retry_count)
            await asyncio.sleep(backoff)

        logger.info("Attempt %d/%d for %s", attempt, retry_count, source)

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,  # merge stderr into stdout
                # POSIX: own process group so timeout/cancel can kill skopeo
                # and any helpers it spawned (see _kill_process_tree).
                start_new_session=_START_NEW_SESSION,
            )

            output_lines: list[str] = []
            try:
                # Total attempt timeout: wraps reading the output *and*
                # waiting for the process to exit.
                await asyncio.wait_for(
                    _run_attempt_io(proc, output_lines, on_output, source),
                    timeout=float(settings.SYNC_TIMEOUT),
                )
            except asyncio.TimeoutError:
                # Raised only by the total attempt budget above (the optional
                # inactivity timeout raises _AttemptInactivityTimeout).
                _kill_process_tree(proc)
                await proc.wait()
                if output_lines:
                    all_output.append("\n".join(output_lines))
                last_error = (
                    f"Sync timed out after {settings.SYNC_TIMEOUT}s "
                    f"(total attempt timeout)"
                )
                logger.error("Attempt %d timed out (total) for %s", attempt, source)
            except _AttemptInactivityTimeout:
                _kill_process_tree(proc)
                await proc.wait()
                if output_lines:
                    all_output.append("\n".join(output_lines))
                last_error = (
                    f"Sync timed out after {settings.SYNC_INACTIVITY_TIMEOUT}s "
                    f"without output (inactivity timeout)"
                )
                logger.error("Attempt %d timed out (inactivity) for %s", attempt, source)
            except asyncio.CancelledError:
                # Task was cancelled (e.g. user cancelled the sync). Kill the
                # whole skopeo process group so nothing keeps running in the
                # background, then propagate the cancellation. Note: on
                # Python 3.11+ an await inside this handler can raise
                # CancelledError again, so we deliberately do not await
                # proc.wait() here - the event loop's child watcher reaps
                # the process.
                _kill_process_tree(proc)
                logger.warning("Sync cancelled, killed skopeo subprocess for %s", source)
                raise
            else:
                # Attempt finished within the total budget.
                combined = "\n".join(output_lines)
                all_output.append(combined)

                if proc.returncode == 0:
                    finished_at = datetime.now(timezone.utc)
                    logger.info("Sync succeeded for %s after %d attempts", source, attempt)
                    return SyncResult(
                        success=True,
                        output=combined,
                        error="",
                        started_at=started_at,
                        finished_at=finished_at,
                    )

                last_error = combined or "Unknown error (non-zero exit)"
                logger.warning(
                    "Attempt %d failed for %s: %s",
                    attempt, source, last_error[:200],
                )

        except Exception as exc:
            last_error = str(exc)
            logger.error("Attempt %d error for %s: %s", attempt, source, exc)

    finished_at = datetime.now(timezone.utc)
    logger.error(
        "Sync failed for %s after %d attempts: %s", source, retry_count, last_error[:500]
    )
    return SyncResult(
        success=False,
        output="\n".join(all_output),
        error=_classify_sync_error(last_error),
        started_at=started_at,
        finished_at=finished_at,
    )


def _classify_sync_error(error: str) -> str:
    """Append actionable guidance for known registry error patterns.

    The production failure mode was `unauthorized` at the push phase after a
    25-minute transfer; without classification the operator only sees the raw
    registry error and repeats the whole transfer instead of fixing auth.
    """
    lowered = error.lower()
    if "unauthorized" in lowered or "authentication required" in lowered or "401" in lowered:
        return (
            error
            + " | 目标仓库推送鉴权失败：请检查 REGISTRY_AUTH_FILE 中该 registry 的凭据与项目推送权限；"
            "慢链接下传输时长超过推送 token 有效期也会报此错，可先用小镜像验证目标权限"
        )
    if "forbidden" in lowered or "denied" in lowered or "403" in lowered:
        return error + " | 目标仓库拒绝访问：请确认账号对目标项目有推送权限"
    return error
