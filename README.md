# MirrorX

[![CI](https://github.com/ucm-system/mirrorx/actions/workflows/ci.yml/badge.svg)](https://github.com/ucm-system/mirrorx/actions/workflows/ci.yml)
[![Release image](https://github.com/ucm-system/mirrorx/actions/workflows/release.yml/badge.svg)](https://github.com/ucm-system/mirrorx/actions/workflows/release.yml)

基于 **skopeo** 的容器镜像同步系统：把镜像在任意 registry 之间定时或手动同步，
内置 cron 调度、多任务队列、仓库级批量同步（增量对比）、SSE 实时日志与 Web 控制台。
单容器 All-in-one 部署，发布 **linux/amd64 + linux/arm64** 双架构镜像。

## 功能

- **三种任务类型**：单次同步 / cron 定时同步 / 仓库同步（按标签或命名空间自动发现、与目标侧增量对比、逐标签展开子任务）
- **任务队列**：3 并发、FIFO 排队、批量运行/删除/取消、防堆积门控、重启自动恢复
- **慢链接可靠**：单次 attempt 总超时、可选不活动超时、推送前预检（秒级鉴权失败）、skopeo 断点续传、进程组级取消、多网卡出口代理（`--src-proxy`/`--dest-proxy`）
- **可观测**：SSE 实时日志流、最近执行历史、事件循环看门狗、`/api/ready` 暴露 skopeo 版本、失败 Webhook 通知
- **Web 控制台**：单页任务台账与抽屉式检查器（元数据、历史执行、实时终端）、仓库子任务视图、批量操作、暗/亮主题及 `j/k`、`Enter`、`Esc` 键盘导航；React 19 + TypeScript + shadcn/ui

## 架构

```mermaid
flowchart LR
    B[Browser] --> N[nginx :80]
    N -->|/api| API[FastAPI :8000]
    API --> DB[(SQLite WAL)]
    API --> Q[Queue Runner<br/>3 并发]
    Q --> S[skopeo copy<br/>子进程]
    S --> SRC[(源 Registry)]
    S --> DST[(目标 Registry)]
    CRON[APScheduler] -->|仅写入 queued| DB
```

## 快速开始

```bash
docker run -d --name mirrorx -p 8080:80 \
  -v mirrorx-data:/app/data \
  -v ./auth.json:/etc/skopeo/auth.json:ro \
  ghcr.io/ucm-system/mirrorx:latest
```

打开 `http://localhost:8080`，`auth.json` 为 docker 风格凭据文件（模板见
[`auth.json.example`](auth.json.example)），镜像同步能力由容器内的 skopeo 提供。

**Docker Compose**：`docker compose up -d`（见 [`docker-compose.yml`](docker-compose.yml)）

**Kubernetes**：`kubectl apply -f k8s/allinone-deployment.yaml`（单副本 + `Recreate`，
SQLite 单写者约束，hostPath 数据持久化；不要水平扩容）

## API 与 Agent 快速开始

All-in-one 示例中服务源为 `http://localhost:8080`；直接启动后端开发服务器时改用
`http://localhost:8000`。先通过服务发现定位当前实例的接口文档：

```bash
export MIRRORX_URL=http://localhost:8080
curl -sS "$MIRRORX_URL/api"
# OpenAPI / Swagger / ReDoc：/openapi.json、/docs、/redoc
```

创建两个一次性任务并分别入队一次（请将目标前缀替换为实际仓库）：

```bash
curl -sS -X POST "$MIRRORX_URL/api/agent/import" \
  -H "Content-Type: application/json" \
  -H "X-Request-ID: quickstart-import-1" \
  -d '{
    "images": ["docker.io/library/nginx:latest", "docker.io/library/redis:7-alpine"],
    "target_registry": "harbor.example.com/mirror",
    "execute": true
  }'
```

逐项检查响应中的 `success`、`queued` 和 `task_id`；批处理允许部分成功。然后轮询每个任务，
直到 `last_status` 不再是 `queued` / `running`：

```bash
curl -sS "$MIRRORX_URL/api/agent/status/41"       # 替换为实际 task_id
curl -sS "$MIRRORX_URL/api/tasks/41/logs?limit=50"
```

`success=true` 只表示该项任务创建成功，`queued=true` 只表示已异步入队，**都不代表镜像同步完成**。
`execute=false` 会创建 active 但未入队的任务，可稍后调用 `POST /api/tasks/{id}/run`。
每次导入最多 100 个镜像；省略目标时使用的 `registry.example.com/your-project` 只是占位值。
Agent 导入默认跳过源/目标 TLS 验证，生产环境应优先通过常规任务 API 显式启用 TLS 验证。

完整的任务类型、轮询终态、日志/SSE、取消、仓库子任务、批处理、错误格式、限流和部署约束见
**唯一完整 Agent 指南** [`frontend/public/llms-full.txt`](frontend/public/llms-full.txt)
（Web 部署路径 `/llms-full.txt`）；短导航为 `/llms.txt`。

> **安全边界**：管理 API（含 Agent API）当前没有用户认证。请通过可信网关、Ingress 和网络策略限制访问。
> `auth.json` 仅用于出站 Registry 鉴权，不会保护管理 API。默认管理接口限流为每客户端 IP 600 请求/分钟。

## 配置（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `SYNC_TIMEOUT` | `3600` | 单次同步 attempt 总超时（秒） |
| `SYNC_INACTIVITY_TIMEOUT` | `0` | 逐行不活动超时（秒）；`0`=禁用（慢链接下长静默是合法的） |
| `SYNC_PREFLIGHT` | `1` | 传输前 `--dry-run` 预检源/目的鉴权，秒级失败 |
| `SKOPEO_DEBUG` | `0` | skopeo 全局 `--debug`（排障用，输出量大） |
| `SKOPEO_SRC_PROXY` / `SKOPEO_DEST_PROXY` | 空 | 源/目的分别通过 skopeo `--src-proxy` / `--dest-proxy` 走指定代理 |
| `DEFAULT_TARGET_REGISTRY` | `registry.example.com/your-project` | 默认目标仓库前缀（新建任务表单与 Agent API 兜底，经 `/api/health` 下发到 UI） |
| `DEFAULT_RETRY_COUNT` | `3` | 应用层重试次数（skopeo 1.15+ 另有内置重试） |
| `REGISTRY_AUTH_FILE` | `/etc/skopeo/auth.json` | registry 凭据文件路径 |
| `WEBHOOK_URL` | 空 | 同步失败 Webhook 通知 |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` | `600` | 每客户端 IP 的进程内滑动窗口限流 |
| `LOG_LEVEL` / `DB_PATH` / `CORS_ORIGINS` | INFO / `data/sync.db` / `*` | 常规配置 |

完整列表见 [`backend/app/config.py`](backend/app/config.py)；网络路径调优
（hostAliases、出口代理）见 [`docs/RELIABILITY.md`](docs/RELIABILITY.md)。

## 开发

以下命令从仓库根目录开始执行。Windows 可在根目录运行 `start.bat`（后端 `:8000`、前端 `:3000`），
`stop.bat` 停止两者；实际镜像同步仍需 Linux/WSL 中可用的 skopeo。

```bash
# 后端（Python 3.11+）
cd backend
pip install -r requirements.txt -r requirements-dev.txt
python -m uvicorn app.main:app --reload  # :8000
python -m pytest tests/ -v               # in-memory SQLite，mock skopeo/scheduler

# 前端（另一个终端，从仓库根目录进入；Node 20+，React 19 + Tailwind v4 + shadcn/ui）
cd frontend
npm ci
npm run dev                         # :3000，/api 代理到 :8000
npm run typecheck && npm run build  # tsc 先行，类型错误即构建失败
npx playwright test                 # E2E：API 全 mock，无需后端
```

架构规则与敏感区域说明见 [`AGENTS.md`](AGENTS.md)；文档入口见 [`docs/README.md`](docs/README.md)。

## CI / 发版

- **CI 门禁**：所有 PR 与 main 直推自动跑 backend pytest、frontend typecheck/build/Playwright
- **发版**：`git tag v1.1.0 && git push ucm-system v1.1.0` → x86_64（`ubuntu-latest`）与
  arm64（`ubuntu-24.04-arm` 原生 runner）并行构建 → GHCR 多架构 manifest
  （`ghcr.io/ucm-system/mirrorx:v1.1.0` + `:latest`）

## 文档

- [`docs/README.md`](docs/README.md) — 文档导航与当前/历史资料边界
- [`docs/DESIGN.md`](docs/DESIGN.md) — 系统设计（选型、架构、数据模型、API）
- [`docs/RELIABILITY.md`](docs/RELIABILITY.md) — 可靠性加固记录与慢链接调优
- [`docs/requirements.md`](docs/requirements.md) — 历史需求基线（非当前实现规范）
- [`frontend/public/llms.txt`](frontend/public/llms.txt) — Agent 短导航
- [`frontend/public/llms-full.txt`](frontend/public/llms-full.txt) — 唯一完整 Agent/API 操作指南
- [`examples/`](examples/) — curl 与本地启停脚本示例
