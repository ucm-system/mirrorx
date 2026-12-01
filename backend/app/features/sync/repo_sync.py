"""Repo-sync producer: expand a repo-sync task into queued child tasks.

A 'repo' task describes a source repository (all tags of one image, or all
repos under a namespace) plus a target prefix. On each trigger (cron or
manual) it:

  1. checks for in-flight children (anti pile-up gate),
  2. discovers source repos/tags and diffs against the target side
     (incremental: tags that already exist on the target are skipped),
  3. creates one 'once' child task per missing tag, in 'queued' status.

Children flow through the normal queue runner (max 3 concurrent, own logs,
retry, webhooks, cancellable), so the queue runner itself only needs a
dispatch branch for the task type.

The producer writes a SyncLog on the parent task so users can see what was
discovered/skipped/queued and why a run failed - the discovery work itself
produces no skopeo copy output.

Run inside FastAPI's main event loop (dispatched by the queue runner) and
registered in the execution registry, so POST /tasks/{id}/cancel and
deleting the parent cancel the discovery/expansion work.
"""

import asyncio
import logging
import re
from datetime import datetime, timezone

from app.database import SessionLocal
from app.execution import (
    _persist_task_state,
    _is_cancel_requested,
    register_execution,
    unregister_execution,
)
from app.features.sync.discovery import (
    DiscoveryError,
    list_repositories,
    list_tags,
    parse_repo_ref,
)
from app.models import SyncLog, SyncTask

logger = logging.getLogger(__name__)

DISCOVERY_CONCURRENCY = 3  # parallel skopeo list-tags during discovery


def _relative_path(repo_ref: str) -> str:
    """'quay.io/ascend/vllm-ascend' -> 'ascend/vllm-ascend' (path without host)."""
    return parse_repo_ref(repo_ref)[1]


def _compile_tag_filter(expr: str | None) -> re.Pattern | None:
    if not expr:
        return None
    try:
        return re.compile(expr)
    except re.error:
        return None


def _finish_log(log: SyncLog, status: str, lines: list[str], error: str) -> None:
    """Finalize a parent SyncLog with the discovery summary and any errors."""
    log.status = status
    log.finished_at = datetime.now(timezone.utc)
    log.output = "\n".join(lines)
    log.error = error


async def run_repo_sync(parent_id: int, force_full: bool = False) -> None:
    """Expand a repo-sync task into queued child tasks (queue-runner dispatch target).

    force_full skips the target-side incremental diff so every tag is
    re-synced even if it already exists on the target.
    """
    register_execution(parent_id)
    try:
        try:
            await _run_repo_sync(parent_id, force_full=force_full)
        except asyncio.CancelledError:
            cancelled = _is_cancel_requested(parent_id)
            status = "cancelled" if cancelled else "failed"
            error = "仓库同步被用户取消" if cancelled else "仓库同步被终止（服务停机）"
            logger.warning("Repo sync %d cancelled (requested=%s)", parent_id, cancelled)
            _persist_task_state(parent_id, status, error)
            raise
        except Exception as exc:
            logger.exception("Repo sync failed for task %d", parent_id)
            _persist_task_state(parent_id, "failed", str(exc)[:500])
    finally:
        unregister_execution(parent_id)


async def _run_repo_sync(parent_id: int, force_full: bool = False) -> None:
    db = SessionLocal()
    try:
        parent = db.get(SyncTask, parent_id)
        if not parent or parent.task_type != "repo":
            logger.warning("Repo sync %d: task not found or not a repo task", parent_id)
            return
        if parent.status != "active":
            logger.info("Repo sync %d: task is %s, skipping", parent_id, parent.status)
            parent.last_status = ""
            db.commit()
            return

        source = parent.source_repo
        target_prefix = parent.target_repo
        tag_pattern = _compile_tag_filter(parent.tag_filter)
        src_tls = parent.src_tls_verify
        dst_tls = parent.dest_tls_verify

        # Parent execution log: record the discovery/expansion process so users
        # can see what happened (previously the producer left no trace at all).
        started_at = datetime.now(timezone.utc)
        parent.last_run_time = started_at
        parent.last_status = "running"
        db.commit()
        running_log = SyncLog(task_id=parent_id, started_at=started_at, status="running")
        db.add(running_log)
        db.commit()
        log_lines: list[str] = []

        try:
            # Anti pile-up gate: if children from a previous run are still in
            # the queue or running, skip this trigger entirely.
            inflight = db.query(SyncTask).filter(
                SyncTask.parent_id == parent_id,
                SyncTask.last_status.in_(["queued", "running"]),
            ).count()
            if inflight > 0:
                log_lines.append(
                    f"Skipped: {inflight} child tasks from the previous run are still in flight"
                )
                _finish_log(running_log, "success", log_lines, "")
                parent.last_status = "success"
                db.commit()
                return

            if parent.repo_scope == "namespace":
                log_lines.append(f"Listing repositories under {source}")
                repos = await list_repositories(source, tls_verify=src_tls)
            else:
                repos = [source]
            log_lines.append(f"Discovered {len(repos)} repository(ies)")

            if not repos:
                log_lines.append("No repositories found; nothing to sync")
                _finish_log(running_log, "success", log_lines, "")
                parent.last_status = "success"
                db.commit()
                return

            sem = asyncio.Semaphore(DISCOVERY_CONCURRENCY)
            failures: list[str] = []

            # Discover concurrently; collect child tasks. DB writes happen
            # serially after gather to avoid sharing one Session across
            # concurrent coroutines (SQLAlchemy sessions are not async-safe).
            async def handle_repo(repo_ref: str) -> tuple[list[SyncTask], str | None]:
                async with sem:
                    rel = _relative_path(repo_ref)
                    target_repo_ref = f"{target_prefix}/{rel}"
                    try:
                        source_tags = await list_tags(repo_ref, tls_verify=src_tls)
                    except DiscoveryError as exc:
                        return ([], f"{repo_ref}: source list-tags failed: {exc}")
                    if force_full:
                        existing = set()
                        log_lines.append(f"  {repo_ref}: force full re-sync, skipping target diff")
                    else:
                        try:
                            existing = set(await list_tags(target_repo_ref, tls_verify=dst_tls))
                        except DiscoveryError as exc:
                            log_lines.append(
                                f"  target diff failed for {target_repo_ref}: {exc}; syncing all tags"
                            )
                            existing = set()
                    items: list[SyncTask] = []
                    skipped = 0
                    filtered = 0
                    for tag in source_tags:
                        if tag_pattern and not tag_pattern.search(tag):
                            filtered += 1
                            continue
                        if tag in existing:
                            skipped += 1
                            continue
                        items.append(SyncTask(
                            source_image=f"{repo_ref}:{tag}",
                            target_image=f"{target_repo_ref}:{tag}",
                            schedule="",
                            task_type="once",
                            status="active",
                            last_status="queued",
                            src_tls_verify=src_tls,
                            dest_tls_verify=dst_tls,
                            parent_id=parent_id,
                        ))
                    log_lines.append(
                        f"  {repo_ref}: {len(source_tags)} tags, "
                        f"{filtered} filtered, {skipped} already synced, "
                        f"{len(items)} to sync"
                    )
                    return (items, None)

            gathered = await asyncio.gather(*[handle_repo(r) for r in repos])
            created_count = 0
            for items, err in gathered:
                if err:
                    failures.append(err)
                    continue
                if items:
                    db.add_all(items)
                    created_count += len(items)
            if created_count:
                db.commit()
                log_lines.append(f"Queued {created_count} child tasks for execution")

            if failures:
                log_lines.append(f"{len(failures)} repository(ies) failed:")
                log_lines.extend(f"  - {f}" for f in failures)

            status = "failed" if failures else "success"
            parent.last_status = status
            _finish_log(running_log, status, log_lines, "\n".join(failures) if failures else "")
            db.commit()
            logger.info(
                "Repo sync %d done: %d child tasks queued, %d repo failures",
                parent_id, created_count, len(failures),
            )
        finally:
            # Safety net: never leave the running log dangling.
            if running_log.status == "running":
                _finish_log(running_log, parent.last_status or "failed", log_lines, "")
                db.commit()
    finally:
        db.close()