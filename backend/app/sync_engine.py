"""Skopeo-based container image sync engine.

Executes `skopeo copy` commands with proxy support, retry logic,
and real-time output capture. Daemonless by default -- no docker daemon required.

Enhanced with:
- Architecture detection and warning (skopeo 1.17+)
- Built-in retry via --retry-times/--retry-delay
- Parallel layer copying via --image-parallel-copies
"""

import asyncio
import logging
import os
import random
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from app.config import settings

logger = logging.getLogger(__name__)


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
    cmd = [
        settings.SKOPEO_PATH,
        "copy",
        "--all",                       # multi-arch: copy all manifests
    ]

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


def _check_skopeo_builtin_retry_support() -> bool:
    """Check if skopeo supports --retry-times flag (version 1.15+).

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


def _build_env() -> dict[str, str]:
    """Build environment variables for the subprocess.

    Uses the system's existing environment variables (including HTTP_PROXY,
    HTTPS_PROXY, NO_PROXY, etc.). No proxy manipulation is done here.
    In K8s, set proxy env vars on the Deployment.
    """
    return os.environ.copy()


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

    # Check if skopeo supports built-in retry (version 1.15+)
    use_builtin_retry = _check_skopeo_builtin_retry_support()
    if use_builtin_retry:
        logger.info("Skopeo supports built-in retry (--retry-times)")
    else:
        logger.warning("Skopeo does NOT support built-in retry, using application-level retry only")

    cmd = _build_skopeo_command(source, target, src_tls_verify, dest_tls_verify, use_builtin_retry)
    env = _build_env()

    logger.info("Starting sync: %s -> %s (app-retries=%d, builtin=%s)",
                source, target, retry_count, use_builtin_retry)
    logger.debug("Command: %s", " ".join(cmd))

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
            )

            try:
                output_lines: list[str] = []
                while True:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=settings.SYNC_TIMEOUT)
                    if not line:
                        break
                    decoded = line.decode("utf-8", errors="replace").rstrip()
                    output_lines.append(decoded)
                    logger.info("[%s] %s", source, decoded)
                    if on_output:
                        on_output(decoded)

                await proc.wait()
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
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                last_error = f"Sync timed out after {settings.SYNC_TIMEOUT}s"
                logger.error("Attempt %d timed out for %s", attempt, source)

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
        error=last_error,
        started_at=started_at,
        finished_at=finished_at,
    )
