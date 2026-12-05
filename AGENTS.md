# AGENTS.md

MirrorX: container image sync system (skopeo) with cron scheduling, multi-task queuing, webhook notifications, and a web UI. FastAPI + SQLite backend, Vite/React frontend.

## Commands

```bash
# Backend (Windows dev: start.bat → :8000 / :3000; stop.bat kills both)
cd backend
pip install -r requirements.txt -r requirements-dev.txt
python -m uvicorn app.main:app --reload  # dev server :8000
python -m pytest tests/ -v               # in-memory SQLite, mocked skopeo/scheduler
alembic revision --autogenerate -m "desc" && alembic upgrade head   # migrations

# Frontend
cd frontend
npm run dev                          # :3000, /api proxied to :8000
npm run typecheck                    # tsc --noEmit — run before build/PRs
npm run build                        # NOTE: runs tsc first, so type errors fail the build
npx playwright test                  # E2E, mocks API via page.route()

# Full local E2E on real Docker (two Registry v2 + real skopeo sync):
bash scripts/local-e2e.sh            # see .zcode/skills/mirrorx-local-e2e/SKILL.md
```
No linter is configured in either package.

## API and documentation contracts

- `GET /api` is service discovery. OpenAPI, Swagger UI, and ReDoc are `/openapi.json`, `/docs`, and `/redoc` (server root, not under `/api`). Keep discovery links and schemas consistent when routes change.
- `POST /api/agent/import` accepts 1–100 images. Each result has `success` (task created) and `queued` (queued for execution); neither means the image copy completed. `execute=true` must queue each task exactly once during creation—do not call `run_task` again. `execute=false` creates an active, unqueued once task. The omitted target comes from the `DEFAULT_TARGET_REGISTRY` env var (default placeholder `registry.example.com/your-project`, also surfaced via `GET /api/health`), and Agent imports default both TLS verification flags to false.
- `frontend/public/llms.txt` is short navigation. `frontend/public/llms-full.txt` is the **single canonical full Agent guide**; update it for automation-visible behavior and do not create another duplicate Agent guide. `docs/README.md` is the documentation index.
- Management APIs (including Agent APIs) currently have no user authentication. Registry `auth.json` only authenticates outbound registry access. Default management rate limiting is 600 requests/minute/client IP; request IDs and both MirrorX error-envelope and FastAPI `detail` forms are API contracts.

## Architecture rules (backend)

- `backend/app/execution.py` is the **single source of truth** for running an image sync (`execute_sync`), writing logs, and posting webhooks. `queue_runner.py` dispatches once/scheduled tasks to it; `scheduler.py` (APScheduler cron) only writes `last_status='queued'` and must never execute a sync directly. Repo producers have their own discovery/expansion implementation in `repo_sync.py`, while their image-copy children still use `execute_sync`. Do not add parallel sync/log logic elsewhere.
- Concurrency: max 3 parallel syncs, enforced by an `asyncio.Semaphore` in `execution.py` — it only works in FastAPI's main event loop, so `queue_runner.py` must run there too (never spawn it with `asyncio.run()`).
- Task queue protocol: submit = set `last_status='queued'` (DB write only). Queue runner polls every 5 s, flips `queued` → `running` **before** dispatch (prevents duplicate dispatch on overlap), runs `execute_sync`, then success/failed/cancelled. On restart, leftover `queued` rows resume, leftover `running` rows are cleaned by lifespan. New `last_status` values or additional statuses must stay consistent across `execution.py`, `queue_runner.py`, `schemas.py`, and the frontend.
- `execution._active_executions` is the cancellable-task registry: `execute_sync` and the repo producer both register, so `POST /api/tasks/{id}/cancel` and `cancel_and_wait` work for either. `sync_engine.sync_image` kills the skopeo subprocess on cancellation.
- **Repo-sync tasks** (`task_type='repo'`): cron/manual trigger → queue runner dispatches to `app/features/sync/repo_sync.py` (`run_repo_sync`), which discovers repos/tags, diffs against the target side (`skopeo list-tags`), and creates one `once` child task per missing tag (`parent_id` links back; children flow through the normal queue). Discovery lives in `app/features/sync/discovery.py`: `skopeo list-tags`, Quay API v1 for quay.io namespaces, Registry v2 `/_catalog` for others. Anti pile-up gate: a trigger is skipped while children are queued/running. `GET /api/tasks?parent_id=N` lists children; deleting a parent cascades cancels/deletes its children.
- REST API lives in `backend/app/api/` (`tasks.py`, `agent.py`). Business logic is layered under `app/features/tasks/` (controller → service → repository). Pydantic v2 schemas + enums in `schemas.py`; ORM in `models.py`; SQLite via SQLAlchemy in `database.py`.
- Schema changes need an Alembic migration (`backend/alembic/`).

## Frontend (TypeScript + shadcn/ui — migration complete)

The frontend is fully TypeScript with Tailwind CSS v4 and shadcn/ui (radix-nova style): `App.tsx` composes feature components in `src/components/*.tsx` (CommandBar/StatsLine/TaskLedger/TaskInspector/TaskFormDialog/…), generated primitives live in `src/components/ui/`, helpers in `src/lib/`. State is React Query (`@tanstack/react-query`) via `src/hooks/useTasks.ts`; the typed API client is `src/api/client.ts` (no `api.js`/JSX legacy files remain). React 19 is required — shadcn nova components pass `ref` as a plain prop (dropped by React 18, breaks Radix Popper anchoring). Dark mode uses `next-themes` (class strategy, `storageKey='mirrorx-theme'`), toast via sonner, icons via lucide-react. Keep `npm run typecheck` green. No router — single page in `App.tsx`. E2E specs live in `frontend/tests/dashboard.spec.cjs` (API mocked via `page.route()`) and `frontend/tests/docs.spec.cjs` (static Agent documents).

## Gotchas

- `skopeo` must be on PATH or set `SKOPEO_PATH`; it doesn't run natively on Windows — sync dev/testing happens under WSL/Linux (see `scripts/wsl-docker.sh`, `docs/WSL_DOCKER_FIX.md`).
- `datetime.utcnow()` is deprecated — use timezone-aware `datetime.now(timezone.utc)` (tests already updated).
- Proxies are passed per-registry via `--src-proxy`/`--dest-proxy` skopeo flags, not environment variables.
- SQLite is single-node: K8s runs 1 replica with `Recreate` strategy; never scale out.
- Backend tests patch `app.execution.sync_image` (the execution layer's imported reference) and use in-memory SQLite (`StaticPool`) via `backend/tests/conftest.py` — new execution behavior must be testable the same way.
- **Sync timeout semantics** (reliability fix, see `docs/RELIABILITY.md`): `SYNC_TIMEOUT` bounds one skopeo attempt **as a whole** (`asyncio.wait_for` around `_run_attempt_io`), NOT per output line; `SYNC_INACTIVITY_TIMEOUT` (default 0 = disabled) optionally bounds silence between lines — slow links legitimately stay silent while copying a large layer, don't re-enable a per-line kill casually.
- **SSE lock discipline** (`controller.py stream_logs`): `_stream_lock` is also taken by `execution._output_cb` on the event loop. The SSE generator must only *snapshot* under that lock — never hold it across a `yield`, `await`, or DB call, or a slow client's backpressure will stall the whole event loop and the K8s liveness probe will restart the container.
- The subprocess runs with `start_new_session=True` on POSIX; kill it via `sync_engine._kill_process_tree` (process group) — not bare `proc.kill()`.
- `main.py` runs an event-loop watchdog logging lag > 2 s; treat its warnings as regressions (something blocked the loop).
- SQLite uses WAL + `synchronous=NORMAL` + 30 s busy timeout (set per connection in `database.py`; skipped for in-memory test DBs).
- Cron jobs use `Asia/Shanghai`; the UI obtains human-readable text from `GET /api/tasks/cron/describe?expr=...` (backend `cron_descriptor`), not a frontend-only static description.

## Read before changing sensitive areas

- `docs/README.md` — documentation index and current/historical boundaries.
- `docs/DESIGN.md` — current product/architecture intent; `docs/requirements.md` is a historical requirements baseline, not the current specification.
- `docs/RELIABILITY.md` — reliability failure chains, timeout semantics, and network-tuning options.
- `backend/app/queue_runner.py` and `backend/app/execution.py` docstrings — they document the queue protocol in detail.