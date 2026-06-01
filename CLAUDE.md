# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## MirrorX - Container Image Sync System

Syncs container images between registries using `skopeo`, with cron scheduling, retry logic, webhook notifications, and a web UI.

## Quick Commands

```bash
# Development (Windows)
start.bat          # starts backend on :8000 and frontend on :3000
stop.bat           # kills both

# Backend
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload          # dev server on :8000

# Database migration
cd backend
alembic revision --autogenerate -m "description"  # generate migration
alembic upgrade head                               # apply migrations

# Frontend
cd frontend
npm install
npm run dev          # dev server on :3000 with /api proxy to :8000
npm run build        # production build → dist/

# Tests - Backend (74 tests)
cd backend
pytest tests/ -v                        # all tests
pytest tests/ -k test_api               # filter by file
pytest tests/ -k "test_create"          # filter by name
pytest tests/ --cov=app --cov-report=term-missing  # with coverage

# Tests - Frontend (13 E2E tests)
cd frontend
npx playwright test                     # all E2E tests
npx playwright test -g "creates"       # filter by test name

# Docker
docker build -t mirrorx:latest .        # all-in-one image
docker compose up -d                    # via docker-compose

# K8s
kubectl apply -f k8s/allinone-deployment.yaml
```

## Architecture

```
Browser → nginx(:80) → static React SPA
                    → proxy /api → uvicorn(:8000) → FastAPI
                                                      ↓
                                            SQLite ← APScheduler → skopeo (subprocess)
                                            (sync.db)   (cron)      (image transfer)
```

**3 deployment modes:**
1. **Dev** (`start.bat`): separate uvicorn + Vite dev server
2. **Docker** (`Dockerfile`): single container with nginx + uvicorn + skopeo
3. **K8s** (`k8s/allinone-deployment.yaml`): single pod, 1 replica, hostPath persistence

**1 replica constraint:** SQLite is single-node. Deployment uses `Recreate` strategy.

## Backend Structure

| File | Responsibility |
|------|---------------|
| `app/main.py` | FastAPI entry, lifespan context manager for startup/shutdown |
| `app/config.py` | pydantic-settings: env vars + .env file support |
| `app/database.py` | SQLite engine, session factory, `init_db()` |
| `app/models.py` | `SyncTask` + `SyncLog` ORM models with indexes |
| `app/schemas.py` | Pydantic v2 schemas with TaskStatus/TaskType/LogStatus enums |
| `app/execution.py` | **Shared sync logic** — single source of truth for `execute_sync()` |
| `app/sync_engine.py` | skopeo subprocess + retry with exponential backoff, per-registry proxy |
| `app/scheduler.py` | APScheduler with `asyncio.run()` wrapper for async sync functions |
| `app/api/tasks.py` | REST endpoints: CRUD, actions, pagination, search, cron describe |

**Key API endpoints:**
- `GET /api/tasks` — paginated list with `?search=`, `?status=`, `?task_type=` filters
- `POST /api/tasks` — create task (validates cron, runs immediately for one-time)
- `GET /api/tasks/cron/describe?expr=...` — human-readable cron description
- `POST /api/tasks/{id}/run` — manual trigger
- `POST /api/tasks/batch-run` — run all active tasks
- `GET /api/tasks/{id}/logs?limit=50` — execution logs

**Important patterns:**
- `execution.py` is the single source of truth for sync+log+webhook logic. Both `scheduler.py` and `api/tasks.py` delegate to it.
- APScheduler calls `_sync_and_log_wrapper` (sync) which uses `asyncio.run()` to call `execute_sync` (async).
- Models use `src_tls_verify`/`dest_tls_verify` booleans; sync_engine passes `--src-tls-verify`/`--dest-tls-verify` to skopeo.
- Proxies are passed via `--src-proxy`/`--dest-proxy` flags (skopeo 1.14+), not environment variables.

## Frontend Structure

| File | Responsibility |
|------|---------------|
| `src/App.jsx` | Stats cards, auto-refresh for running tasks, dark mode toggle, version from health API |
| `src/api.js` | Fetch client with 30s timeout (AbortController), paginated listTasks |
| `src/utils.js` | Shared `fmt()` and `truncate()` utilities |
| `src/components/TaskList.jsx` | Task table with search/filter toolbar |
| `src/components/TaskForm.jsx` | Create/Edit form: task type, cron preview (debounced), TLS checkboxes |
| `src/components/LogViewer.jsx` | Log modal with copy button, auto-refresh for running tasks |
| `src/components/StatusBadge.jsx` | Color-coded status pills |
| `src/index.css` | Design tokens, dark mode (`prefers-color-scheme` + `[data-theme]`) |

**No router, no state management lib** — single page, `useState` for state.

## Testing

**Backend tests** use in-memory SQLite (`StaticPool`) via `conftest.py` fixtures. Scheduler functions are mocked. All 74 tests pass.

**Frontend E2E tests** use Playwright with `page.route()` to mock API responses. API returns `PaginatedTasks` format (`{items, total, skip, limit}`). All 13 tests pass.

## Important Details

- `skopeo` must be on PATH or set via `SKOPEO_PATH` env var. Not available on Windows natively — requires WSL/Linux.
- Database migrations via Alembic: `alembic upgrade head` (run in `start.sh` before uvicorn starts).
- One-time tasks (`task_type: once`) execute immediately and transition to `completed`. Excluded from scheduler.
- Config supports `.env` file via `pydantic-settings`.
- K8s env vars managed via ConfigMap + Secret (not inline in Deployment).
- Version injected via `APP_VERSION` env var / Dockerfile `ARG VERSION`.
