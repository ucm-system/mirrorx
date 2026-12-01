# AGENTS.md

MirrorX: container image sync system (skopeo) with cron scheduling, multi-task queuing, webhook notifications, and a web UI. FastAPI + SQLite backend, Vite/React frontend.

## Commands

```bash
# Backend (Windows dev: start.bat → :8000 / :3000; stop.bat kills both)
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload        # dev server :8000
pytest tests/ -v                     # 139 tests (in-memory SQLite, mocked skopeo/scheduler)
alembic revision --autogenerate -m "desc" && alembic upgrade head   # migrations

# Frontend
cd frontend
npm run dev                          # :3000, /api proxied to :8000
npm run typecheck                    # tsc --noEmit — run before build/PRs
npm run build                        # NOTE: runs tsc first, so type errors fail the build
npx playwright test                  # E2E, mocks API via page.route()
```
No linter is configured in either package.

## Architecture rules (backend)

- `backend/app/execution.py` is the **single source of truth** for running a sync (`execute_sync`), writing logs, and posting webhooks. Both `scheduler.py` (APScheduler cron) and `queue_runner.py` must delegate to it — do not add parallel sync/log logic elsewhere.
- Concurrency: max 3 parallel syncs, enforced by an `asyncio.Semaphore` in `execution.py` — it only works in FastAPI's main event loop, so `queue_runner.py` must run there too (never spawn it with `asyncio.run()`).
- Task queue protocol: submit = set `last_status='queued'` (DB write only). Queue runner polls every 5 s, flips `queued` → `running` **before** dispatch (prevents duplicate dispatch on overlap), runs `execute_sync`, then success/failed/cancelled. On restart, leftover `queued` rows resume, leftover `running` rows are cleaned by lifespan. New `last_status` values or additional statuses must stay consistent across `execution.py`, `queue_runner.py`, `schemas.py`, and the frontend.
- `execution._active_executions` is the cancellable-task registry: `execute_sync` and the repo producer both register, so `POST /api/tasks/{id}/cancel` and `cancel_and_wait` work for either. `sync_engine.sync_image` kills the skopeo subprocess on cancellation.
- **Repo-sync tasks** (`task_type='repo'`): cron/manual trigger → queue runner dispatches to `app/features/sync/repo_sync.py` (`run_repo_sync`), which discovers repos/tags, diffs against the target side (`skopeo list-tags`), and creates one `once` child task per missing tag (`parent_id` links back; children flow through the normal queue). Discovery lives in `app/features/sync/discovery.py`: `skopeo list-tags`, Quay API v1 for quay.io namespaces, Registry v2 `/_catalog` for others. Anti pile-up gate: a trigger is skipped while children are queued/running. `GET /api/tasks?parent_id=N` lists children; deleting a parent cascades cancels/deletes its children.
- REST API lives in `backend/app/api/` (`tasks.py`, `agent.py`). Business logic is layered under `app/features/tasks/` (controller → service → repository). Pydantic v2 schemas + enums in `schemas.py`; ORM in `models.py`; SQLite via SQLAlchemy in `database.py`.
- Schema changes need an Alembic migration (`backend/alembic/`).

## Frontend (TypeScript + shadcn/ui — migration complete)

The frontend is fully TypeScript with Tailwind CSS v4 and shadcn/ui (radix-nova style): `App.tsx` composes feature components in `src/components/*.tsx` (AppHeader/StatsCards/FilterToolbar/TaskTable/TaskFormDialog/LogViewerDialog/…), generated primitives live in `src/components/ui/`, helpers in `src/lib/`. State is React Query (`@tanstack/react-query`) via `src/hooks/useTasks.ts`; the typed API client is `src/api/client.ts` (no `api.js`/JSX legacy files remain). React 19 is required — shadcn nova components pass `ref` as a plain prop (dropped by React 18, breaks Radix Popper anchoring). Dark mode uses `next-themes` (class strategy, `storageKey='mirrorx-theme'`), toast via sonner, icons via lucide-react. Keep `npm run typecheck` green. No router — single page in `App.tsx`. E2E specs live in `frontend/tests/dashboard.spec.cjs` and mock `/api` via `page.route()`.

## Gotchas

- `skopeo` must be on PATH or set `SKOPEO_PATH`; it doesn't run natively on Windows — sync dev/testing happens under WSL/Linux (see `scripts/wsl-docker.sh`, `docs/WSL_DOCKER_FIX.md`).
- `datetime.utcnow()` is deprecated — use timezone-aware `datetime.now(timezone.utc)` (tests already updated).
- Proxies are passed per-registry via `--src-proxy`/`--dest-proxy` skopeo flags, not environment variables.
- SQLite is single-node: K8s runs 1 replica with `Recreate` strategy; never scale out.
- Backend tests patch `app.sync_engine.sync_image` and use in-memory SQLite (`StaticPool`) via `backend/tests/conftest.py` — new execution behavior must be testable the same way.
- **Sync timeout semantics** (reliability fix, see `docs/RELIABILITY.md`): `SYNC_TIMEOUT` bounds one skopeo attempt **as a whole** (`asyncio.wait_for` around `_run_attempt_io`), NOT per output line; `SYNC_INACTIVITY_TIMEOUT` (default 0 = disabled) optionally bounds silence between lines — slow links legitimately stay silent while copying a large layer, don't re-enable a per-line kill casually.
- **SSE lock discipline** (`controller.py stream_logs`): `_stream_lock` is also taken by `execution._output_cb` on the event loop. The SSE generator must only *snapshot* under that lock — never hold it across a `yield`, `await`, or DB call, or a slow client's backpressure will stall the whole event loop and the K8s liveness probe will restart the container.
- The subprocess runs with `start_new_session=True` on POSIX; kill it via `sync_engine._kill_process_tree` (process group) — not bare `proc.kill()`.
- `main.py` runs an event-loop watchdog logging lag > 2 s; treat its warnings as regressions (something blocked the loop).
- SQLite uses WAL + `synchronous=NORMAL` + 30 s busy timeout (set per connection in `database.py`; skipped for in-memory test DBs).

## Read before changing sensitive areas

- `docs/DESIGN.md`, `docs/requirements.md` — product/architecture intent.
- `CLAUDE.md` — useful overview but **partially stale** (predates the queue runner, `app/features/`, and the frontend TS/React Query migration); trust AGENTS.md and the code over it.
- `backend/app/queue_runner.py` and `backend/app/execution.py` docstrings — they document the queue protocol in detail.