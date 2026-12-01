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
- **Web 控制台**：暗色台账风格（暗/亮主题）、双栏检查器（元数据 + 历史执行 + 实时终端）、键盘导航（`j/k`/`enter`）、React 19 + shadcn/ui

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
    CRON[APScheduler] -->|入队| DB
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
SQLite 单写者约束，hostPath 数据持久化）

## 配置（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `SYNC_TIMEOUT` | `3600` | 单次同步 attempt 总超时（秒） |
| `SYNC_INACTIVITY_TIMEOUT` | `0` | 逐行不活动超时（秒）；`0`=禁用（慢链接下长静默是合法的） |
| `SYNC_PREFLIGHT` | `1` | 传输前 `--dry-run` 预检源/目的鉴权，秒级失败 |
| `SKOPEO_DEBUG` | `0` | skopeo 全局 `--debug`（排障用，输出量大） |
| `SKOPEO_SRC_PROXY` / `SKOPEO_DEST_PROXY` | 空 | 源/目的各自走指定代理（多网卡出口） |
| `DEFAULT_RETRY_COUNT` | `3` | 应用层重试次数（skopeo 1.15+ 另有内置重试） |
| `REGISTRY_AUTH_FILE` | `/etc/skopeo/auth.json` | registry 凭据文件路径 |
| `WEBHOOK_URL` | 空 | 同步失败 Webhook 通知 |
| `LOG_LEVEL` / `DB_PATH` / `CORS_ORIGINS` | INFO / `data/sync.db` / `*` | 常规配置 |

完整列表见 [`backend/app/config.py`](backend/app/config.py)；网络路径调优
（hostAliases、出口代理）见 [`docs/RELIABILITY.md`](docs/RELIABILITY.md)。

## 开发

```bash
# 后端（Python 3.11+；Windows 开发用 start.bat）
cd backend
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests/ -v          # 150 用例：in-memory SQLite，skopeo/SSE 全 mock

# 前端（Node 20+，React 19 + Tailwind v4 + shadcn/ui）
cd frontend
npm ci
npm run dev                         # :3000，/api 代理到 :8000
npm run typecheck && npm run build  # tsc 先行，类型错误即构建失败
npx playwright test                 # E2E：API 全 mock，无需后端
```

架构规则与敏感区域说明见 [`AGENTS.md`](AGENTS.md)；设计文档见 [`docs/`](docs/)。

## CI / 发版

- **CI 门禁**：所有 PR 与 main 直推自动跑 backend pytest、frontend typecheck/build/Playwright
- **发版**：`git tag v1.1.0 && git push ucm-system v1.1.0` → x86_64（`ubuntu-latest`）与
  arm64（`ubuntu-24.04-arm` 原生 runner）并行构建 → GHCR 多架构 manifest
  （`ghcr.io/ucm-system/mirrorx:v1.1.0` + `:latest`）

## 文档

- [`docs/DESIGN.md`](docs/DESIGN.md) — 系统设计（选型、架构、数据模型、API）
- [`docs/RELIABILITY.md`](docs/RELIABILITY.md) — 可靠性加固记录与慢链接调优
- [`docs/requirements.md`](docs/requirements.md) — 需求说明
- [`examples/`](examples/) — curl 与本地启停脚本示例
