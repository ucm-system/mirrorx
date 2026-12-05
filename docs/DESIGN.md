# MirrorX 系统设计文档

## 文档概述

| 项目信息 | |
|---|---|
| **项目名称** | MirrorX - Container Image Sync System |
| **版本** | 1.0.0 |
| **文档状态** | 当前系统设计（持续维护） |
| **编写日期** | 2026-04-20 |
| **最近校正** | 2026-12-04 |

本文说明当前架构与关键 API 约定；早期原始需求见 [`requirements.md`](requirements.md)（历史基线）。自动化调用的唯一完整操作指南为 `/llms-full.txt`（源文件 [`../frontend/public/llms-full.txt`](../frontend/public/llms-full.txt)），精确字段以 `/openapi.json` 为准。

---

## 目录

1. [需求分析](#1-需求分析)
2. [技术选型](#2-技术选型)
3. [系统架构](#3-系统架构)
4. [核心模块设计](#4-核心模块设计)
5. [同步流程详解](#5-同步流程详解)
6. [网络受限环境下的代理传递](#6-网络受限环境下的代理传递)
7. [数据模型设计](#7-数据模型设计)
8. [API 接口设计](#8-api-接口设计)
9. [部署方案](#9-部署方案)
10. [安全设计](#10-安全设计)
11. [可观测性](#11-可观测性)

---

## 1. 需求分析

### 1.1 业务背景

在企业级容器化环境中，镜像仓库的可用性和访问效率直接影响 CI/CD 流程的稳定性。常见痛点包括：

```mermaid
mindmap
  root((镜像同步痛点))
    外部依赖风险
      Docker Hub 限速
      Harbor 服务不可达
      网络波动导致拉取失败
    内网环境限制
      无法直连公网
      需通过代理访问
      TLS 证书问题
    多集群管理
      不同集群镜像版本不一致
      缺乏统一镜像来源
      难以追溯同步历史
    运维效率低下
      手动同步耗时
      缺乏自动化调度
      同步失败无告警
```

### 1.2 核心需求

| 需求类别 | 需求描述 | 优先级 |
|---|---|---|
| **镜像同步** | 支持多架构镜像同步，保留所有 Manifest | P0 |
| **调度执行** | 支持 Cron 定时调度与单次手动触发 | P0 |
| **代理穿透** | 支持通过 HTTP 代理访问受限网络环境 | P0 |
| **TLS 控制** | 源/目标 Registry TLS 验证独立配置 | P1 |
| **认证支持** | 支持 Registry 用户名密码认证 | P1 |
| **失败告警** | Webhook 通知同步失败事件 | P1 |
| **历史追溯** | 记录每次同步的完整输出日志 | P2 |
| **实时监控** | Web UI 展示同步状态与实时输出流 | P2 |

### 1.3 功能用例

```mermaid
flowchart LR
    subgraph 用户操作
        A[创建同步任务]
        B[配置 Cron 表达式]
        C[手动触发入队]
        D[查看同步日志]
        E[暂停/恢复任务]
    end

    subgraph 系统响应
        A --> F[验证配置并入库]
        B --> G[注册到调度器]
        C --> H[写入 last_status=queued]
        D --> I[返回历史记录]
        E --> J[更新调度状态]
    end

    subgraph 后台处理
        G --> K[Cron 触发仅入队]
        K --> L[Queue Runner 分派并调用 Skopeo]
        L --> M[记录执行日志]
        M --> N{是否成功}
        N -- 失败 --> O[发送 Webhook]
        N -- 成功 --> P[更新状态]
    end
```

### 1.4 非功能需求

| 指标 | 目标值 | 说明 |
|---|---|---|
| **可用性** | 99.9% | 单实例部署，服务重启自动恢复调度 |
| **响应时间** | < 200ms | API 响应时间（不含同步执行） |
| **并发能力** | 3 任务 | 同一实例同时执行的最大同步任务数，其余任务在数据库队列等待 |
| **数据持久性** | SQLite | 本地数据库，支持 Alembic 迁移 |
| **部署模式** | 单容器 | All-in-one 部署，无外部依赖 |

---

## 2. 技术选型

### 2.1 镜像同步工具选型

#### 2.1.1 为什么选择 Skopeo

在容器镜像同步领域，主流工具包括 `docker pull/push`、`skopeo` 和 `img`。以下是对比分析：

```mermaid
quadrantChart
    title 镜像同步工具能力矩阵
    x-axis 低集成度 --> 高集成度
    y-axis 低灵活性 --> 高灵活性
    quadrant-1 推荐选择
    quadrant-2 可选方案
    quadrant-3 不推荐
    quadrant-4 慎用
    Docker: [0.2, 0.3]
    Skopeo: [0.9, 0.85]
    Img: [0.5, 0.6]
    Crane: [0.7, 0.75]
```

| 工具 | 优势 | 劣势 | 适用场景 |
|---|---|---|---|
| **docker** | 简单易用，生态完善 | 需要 Daemon 运行，有 root 权限风险，无内置重试 | 开发环境 |
| **skopeo** | Daemonless，支持代理，内置重试，多架构同步 | 命令行参数较复杂 | 生产环境镜像同步 |
| **img** | Daemonless，rootless | 工具活跃度低，缺少企业级特性 | 个人项目 |
| **crane** | Go 实现，轻量 | 功能较 skopeo 少 | CI/CD 场景 |

#### 2.1.2 Skopeo 关键特性

```mermaid
flowchart TB
    subgraph Skopeo核心能力
        A[Daemonless架构]
        B[多架构镜像支持]
        C[内置重试机制]
        D[环境代理与Per-Registry代理]
        E[TLS独立控制]
        F[Registry认证]
    end

    A --> A1[无需 Docker Daemon]
    A --> A2[容器内直接运行]
    A --> A3[无特权风险]

    B --> B1[--all 标志]
    B --> B2[保留所有 Manifest]
    B --> B3[ARM/AMD64 同时同步]

    C --> C1[--retry-times]
    C --> C2[--retry-delay]
    C --> C3[指数退避策略]

    D --> D1[继承 HTTP_PROXY 等环境变量]
    D --> D2[--src-proxy / --dest-proxy]
    D --> D3[源与目标独立出口]

    E --> E1[--src-tls-verify]
    E --> E2[--dest-tls-verify]
    E --> E3[内网自签名证书]

    F --> F1[--authfile]
    F --> F2[JSON 认证文件]
    F --> F3[多 Registry 配置]
```

**选型结论**：Skopeo 是唯一同时满足以下需求的工具：

1. ✅ **Daemonless** - 可在容器内直接运行，无 Docker Daemon 依赖
2. ✅ **代理支持** - 继承全局环境变量，并通过 `--src-proxy` / `--dest-proxy` 为源和目标分别指定代理
3. ✅ **TLS 灵活控制** - 源/目标 Registry TLS 验证独立开关
4. ✅ **多架构同步** - `--all` 标志保留所有 Manifest（ARM/AMD64）
5. ✅ **内置重试** - v1.15+ 支持 `--retry-times` 自动重试
6. ✅ **认证支持** - `--authfile` 支持多 Registry 认证配置

### 2.2 后端技术栈

| 技术 | 版本 | 选型理由 |
|---|---|---|
| **FastAPI** | 0.115+ | 异步支持、自动 OpenAPI 文档、Pydantic 验证 |
| **SQLAlchemy** | 2.0+ | ORM 抽象、Alembic 迁移支持 |
| **APScheduler** | 3.10+ | 后台调度、CronTrigger 支持、持久化恢复 |
| **Pydantic** | 2.0+ | 类型安全、Schema 验证、.env 配置 |
| **SQLite** | 3.x | 轻量级、零配置、单文件存储 |

### 2.3 前端技术栈

| 技术 | 版本 | 选型理由 |
|---|---|---|
| **React** | 19 | 组件化开发；shadcn nova/Radix 组件依赖 ref 作为普通 prop 的行为 |
| **TypeScript** | 5.6+ | 前端全量类型化，`npm run typecheck` 作为门禁 |
| **Vite** | 5+ | 快速构建、HMR 开发体验 |
| **Tailwind CSS + shadcn/ui** | 4.x | 原子样式与可组合 Radix 基础组件 |
| **TanStack React Query** | 5.x | 服务端状态、缓存、轮询与 mutation 管理 |
| **无路由库** | - | 单页面任务台账，无多路由需求 |

### 2.4 部署技术栈

| 技术 | 选型理由 |
|---|---|
| **Docker** | 基于 `quay.io/skopeo/stable` 官方镜像，集成 Python/nginx |
| **nginx** | 静态文件服务 + API 反向代理，同一容器内 |
| **Kubernetes** | Deployment + ConfigMap + Secret，支持 Ingress 接入 |

---

## 3. 系统架构

### 3.1 整体架构图

```mermaid
flowchart TB
    subgraph 用户层
        Browser[浏览器用户]
    end

    subgraph 网络层
        Ingress[K8s Ingress]
        Nginx[nginx:80]
    end

    subgraph 应用层
        SPA[React 19 SPA]
        API[FastAPI :8000]
        Scheduler[APScheduler<br/>仅负责 Cron 入队]
        Queue[Queue Runner<br/>主事件循环，5 秒轮询]
        Execution[execute_sync / run_repo_sync]
    end

    subgraph 数据层
        SQLite[(SQLite WAL sync.db)]
    end

    subgraph 执行层
        Skopeo[skopeo subprocess<br/>最多 3 个同步槽]
    end

    subgraph 外部服务
        SrcRegistry[源 Registry]
        DestRegistry[目标 Registry]
        Webhook[Webhook 服务]
    end

    Browser --> Ingress --> Nginx
    Nginx --> SPA
    Nginx -->|/api/*| API
    
    API --> SQLite
    API -->|注册/移除 Cron Job| Scheduler
    API -->|lifespan 启动| Queue
    Scheduler -->|Cron 触发：仅写 queued| SQLite
    Queue -->|轮询 queued / 预写 running| SQLite
    Queue -->|once/scheduled| Execution
    Queue -->|repo：发现与展开| Execution
    Execution -->|普通镜像及 repo 子任务| Skopeo
    Execution -->|状态与日志| SQLite
    Skopeo --> SrcRegistry
    Skopeo --> DestRegistry

    Execution -->|失败通知| Webhook
```

### 3.2 部署架构图

```mermaid
flowchart LR
    subgraph Docker部署
        D1[Docker Container]
        D1 --> D2[nginx :80]
        D1 --> D3[uvicorn :8000]
        D1 --> D4[skopeo binary]
        D1 --> D5[SQLite /app/data]
    end

    subgraph K8s部署
        K1[Pod - replica: 1]
        K1 --> K2[nginx :80]
        K1 --> K3[uvicorn :8000]
        K1 --> K4[skopeo]
        K1 --> K5[hostPath PVC]
        
        K6[ConfigMap] --> K1
        K7[Secret] --> K1
        K8[Ingress] --> K1
    end

    subgraph 开发环境
        V1[Vite Dev :3000]
        V2[uvicorn :8000]
        V3[SQLite data/]
        V1 -->|proxy /api| V2
    end
```

### 3.3 请求处理流程

```mermaid
sequenceDiagram
    participant U as 用户
    participant N as nginx
    participant F as FastAPI
    participant S as Scheduler
    participant Q as Queue Runner
    participant E as execute_sync / run_repo_sync
    participant K as skopeo
    participant D as SQLite
    participant W as Webhook

    U->>N: HTTP Request
    N->>F: 路径判断
    alt 静态资源
        N-->>U: 返回 SPA 文件
    else API请求
        F->>D: 数据操作
        F-->>N: JSON Response
        N-->>U: 返回数据
    end

    Note over S: Cron 触发只入队，不直接执行
    S->>D: last_status=queued
    Note over Q: 主事件循环每 5 秒轮询，最多 3 并发
    Q->>D: 取 queued；dispatch 前写 running
    Q->>E: asyncio.create_task(...)
    alt 普通 once/scheduled 或 repo 子任务
        E->>D: 创建 SyncLog
        E->>K: subprocess skopeo copy
        K-->>E: 输出流与结果
        alt 同步失败
            E->>W: POST Webhook
        end
        E->>D: 更新 success/failed/cancelled 与日志
    else repo 父任务
        E->>K: list-tags / 仓库发现
        E->>D: 为缺失标签创建 queued 的 once 子任务
    end
```

---

## 4. 核心模块设计

### 4.1 模块职责划分

```mermaid
flowchart TB
    subgraph 入口层
        M[main.py<br/>应用生命周期]
    end

    subgraph API层
        C[controller.py<br/>HTTP 路由]
    end

    subgraph 业务层
        SV[service.py<br/>业务逻辑]
        SC[scheduler.py<br/>Cron 注册与入队]
        QR[queue_runner.py<br/>5 秒轮询与分派]
        EX[execution.py<br/>同步执行]
        RS[repo_sync.py<br/>仓库发现与子任务展开]
    end

    subgraph 基础层
        DB[database.py<br/>数据库连接]
        RP[repository.py<br/>数据访问]
        SE[sync_engine.py<br/>Skopeo封装]
        CF[config.py<br/>配置管理]
        ER[errors.py<br/>错误定义]
    end

    M --> C --> SV --> RP --> DB
    SV --> SC
    M --> QR
    QR --> EX --> SE
    QR --> RS --> DB
    SV --> CF
    C --> ER
```

### 4.2 模块详细设计

#### 4.2.1 main.py - 应用入口

```mermaid
stateDiagram-v2
    [*] --> Startup
    Startup --> InitDB: 初始化数据库
    InitDB --> CleanStale: 清理残留状态
    CleanStale --> StartScheduler: 启动调度器（恢复 scheduled/repo Cron）
    StartScheduler --> StartQueue: 启动主事件循环 Queue Runner
    StartQueue --> StartWatchdog: 启动事件循环看门狗
    StartWatchdog --> Running: 服务运行；遗留 queued 自动恢复
    
    Running --> Shutdown: 收到信号
    Shutdown --> StopScheduler: 停止调度
    StopScheduler --> [*]: 服务终止

    note right of Running
        处理 HTTP 请求
        Rate Limit 检查
        Request ID 分配
    end note
```

**职责**：
- 生命周期管理（startup/shutdown）
- CORS 配置
- 安全头注入
- Rate Limit 限流
- 全局异常处理
- 健康检查端点
- `GET /api` 服务发现及 `/openapi.json`、`/docs`、`/redoc` 接口文档
- 启动 Queue Runner 与事件循环看门狗

#### 4.2.2 scheduler.py 与 queue_runner.py - 调度和统一队列

```mermaid
flowchart LR
    subgraph 调度生命周期
        A[start_scheduler] --> B[restore_jobs]
        B --> C[加载 active 且有 Cron 的 scheduled/repo 任务]
        C --> D[注册 CronTrigger]
    end

    subgraph 任务触发
        D --> E[Cron 时间到达]
        E --> F[_sync_and_log_wrapper]
        F --> G{active 且非 queued/running?}
        G -- 否 --> H[跳过本次触发]
        G -- 是 --> I[仅写 last_status=queued]
    end

    subgraph 主事件循环队列
        J[每 5 秒轮询] --> K[按 created_at 取 queued]
        K --> L[检查 3 个同步槽]
        L --> M[dispatch 前批量写 running]
        M --> N{task_type=repo?}
        N -- 是 --> O[run_repo_sync]
        N -- 否 --> P[execute_sync]
    end
```

**核心设计点**：

1. **Scheduler 只入队**：`BackgroundScheduler` 调用同步的 `_sync_and_log_wrapper`，只做数据库写入；不使用 `asyncio.run()`，也不直接调用 `execute_sync`。
2. **统一执行路径**：手动运行、active once 创建、无 Cron 的 repo 创建和 Cron 触发都写入 `queued`。Queue Runner 在 FastAPI 主事件循环中每 5 秒轮询，并在 dispatch 前写入 `running`，避免跨轮询重复分派。
3. **并发控制**：最多 3 个同步操作。Semaphore、取消注册表和 Queue Runner 必须共享主事件循环，不能为每个任务另建事件循环。
4. **任务恢复**：启动时恢复 active 且有非空 Cron 的 `scheduled`/`repo` 任务；`once` 不注册 Cron。遗留 `queued` 由 Queue Runner 继续消费，遗留 `running` 由 lifespan 标为失败。
5. **Cron 描述**：调度时区为 `Asia/Shanghai`。前端通过 `GET /api/tasks/cron/describe?expr=...` 调用后端 `cron_descriptor`，不是前端静态映射。

#### 4.2.3 execution.py - 同步执行（核心）

```mermaid
flowchart TB
    A[execute_sync] --> B[加载任务配置]
    B --> C[创建 Stream Buffer]
    C --> D[记录 last_run_time<br/>Queue 已预写 running]
    D --> E[创建 SyncLog]
    E --> F[调用 sync_image]
    
    F --> G[实时输出回调]
    G --> H[写入 Buffer]
    H --> I[SSE 客户端推送]
    
    F --> J{同步结果}
    J -- 成功 --> K[更新 success]
    J -- 失败 --> L[更新 failed]
    L --> M[发送 Webhook]
    
    K --> N[清理 Buffer]
    L --> N
```

**单一数据源原则**：

`execution.py` 是普通镜像同步、执行日志和失败 Webhook 的**唯一实现**。调用方不再直接从 HTTP controller 或 Scheduler 启动同步：

| 调用方 | 场景 | 关键参数/路径 |
|---|---|---|
| queue_runner.py | once、scheduled 及 repo 展开的 once 子任务 | `execute_sync(..., force=True, pre_started=True)` |
| queue_runner.py | repo 父任务的发现、差异比较与展开 | 分派到 `run_repo_sync`，子任务随后回到普通队列 |
| execution.py | 输出、日志、结果、取消与 Webhook | 所有普通同步共享 |

手动运行和批量运行仅把数据库状态设为 `queued`；Cron 也只入队。Queue Runner 在 dispatch 前预写 `running`，`execute_sync` 获取同一个主事件循环中的 Semaphore 后执行。

#### 4.2.4 sync_engine.py - Skopeo 封装

```mermaid
flowchart TB
    subgraph 命令构建
        A[_build_skopeo_command]
        A --> B[基础参数]
        A --> C[重试参数]
        A --> D[TLS 参数]
        A --> E[认证文件]
    end

    B --> B1[skopeo copy --all]
    C --> C1[--retry-times N]
    C --> C2[--retry-delay 10s]
    C --> C3[--image-parallel-copies 3]
    D --> D1[--src-tls-verify]
    D --> D2[--dest-tls-verify]
    E --> E1[--authfile]

    subgraph 执行流程
        F[sync_image] --> G[检查 Skopeo 可用性]
        G --> H[版本检测]
        H --> I{支持内置重试?}
        I -- 是 --> J[启用 --retry-times]
        I -- 否 --> K[应用层重试]
        J --> L[subprocess 执行]
        K --> L
        L --> M[实时输出捕获]
        M --> N{returncode}
        N -- 0 --> O[返回成功]
        N -- 非0 --> P[应用层重试循环]
        P --> Q[指数退避等待]
        Q --> L
    end
```

**双层重试机制**：

```mermaid
flowchart LR
    subgraph Skopeo内置重试 v1.15+
        A1[--retry-times 3]
        A2[--retry-delay 10s]
        A3[网络层瞬时故障]
    end

    subgraph 应用层重试
        B1[retry_count=3]
        B2[指数退避 2^n 秒]
        B3[严重网络问题]
    end

    A1 --> A2 --> A3
    B1 --> B2 --> B3

    A3 -- 失败 --> B1
```

---

## 5. 同步流程详解

### 5.1 完整同步流程

```mermaid
sequenceDiagram
    participant S as Scheduler/API
    participant D as SQLite
    participant Q as Queue Runner
    participant E as execute_sync
    participant SE as sync_engine
    participant K as skopeo subprocess
    participant R1 as 源 Registry
    participant R2 as 目标 Registry
    participant W as Webhook
    participant SSE as SSE Stream

    S->>D: last_status = queued（仅提交）
    Q->>D: 每 5 秒轮询；dispatch 前 last_status = running
    Q->>E: execute_sync(task_id, pre_started=True)
    E->>D: 查询 SyncTask、记录 last_run_time
    E->>D: 创建 SyncLog (running)
    E->>SE: sync_image(source, target, ...)

    SE->>K: subprocess skopeo copy
    K->>R1: GET manifest
    R1-->>K: 返回镜像元数据
    K->>R1: GET blobs (并行)
    R1-->>K: 返回镜像层
    K->>R2: PUT manifest
    K->>R2: PUT blobs
    
    loop 实时输出
        K-->>SE: stdout line
        SE-->>E: on_output callback
        E-->>SSE: push to buffer
    end

    K-->>SE: exit code
    SE-->>E: SyncResult
    
    alt success
        E->>D: last_status = success
        E->>D: SyncLog.status = success
    else failed
        E->>D: last_status = failed
        E->>D: SyncLog.status = failed
        E->>D: SyncLog.error = message
        E->>W: POST webhook notification
    end

    E->>SSE: clear buffer, send done
```

### 5.2 多架构镜像同步

```mermaid
flowchart TB
    subgraph 源镜像
        A[docker.io/library/nginx:latest]
        A --> B[Manifest List]
        B --> C[amd64 Manifest]
        B --> D[arm64 Manifest]
        B --> E[arm/v7 Manifest]
    end

    subgraph Skopeo处理
        F[skopeo copy --all]
        F --> G[读取 Manifest List]
        G --> H[遍历所有 Manifest]
        H --> I[下载各架构 Blob]
    end

    subgraph 目标镜像
        J[harbor.local/library/nginx:latest]
        J --> K[Manifest List 保留]
        K --> L[amd64 Manifest]
        K --> M[arm64 Manifest]
        K --> N[arm/v7 Manifest]
    end

    A --> F --> J
```

**`--all` 标志的作用**：

| 场景 | 不加 `--all` | 加 `--all` |
|---|---|---|
| 单架构镜像 | 同步单个 Manifest | 同步单个 Manifest |
| 多架构镜像 | 仅同步当前架构 | 同步所有 Manifest |
| 结果 | 目标仅 amd64 | 目标保留 amd64/arm64/armv7 |

### 5.3 任务状态流转

`status` 与 `last_status` 是两个独立维度：前者描述任务是否参与调度，后者描述最近一次入队/执行结果。不要把 `active` 当成同步结果，也不要把一次成功当成永久生命周期状态。

```mermaid
flowchart TB
    subgraph 配置生命周期_status
        A[active] <-->|pause / resume| B[paused]
        A --> C[completed<br/>保留的生命周期终态]
    end

    subgraph 最近执行_last_status
        E[空 / null<br/>尚未入队] --> Q[queued]
        Q --> R[running<br/>Queue Runner dispatch 前写入]
        Q --> X[cancelled<br/>排队中取消]
        R --> S[success]
        R --> F[failed]
        R --> X2[cancelled]
        S --> Q2[queued<br/>手动或下次 Cron]
        F --> Q2
        X --> Q2
        X2 --> Q2
    end
```

- 创建/运行/导入的 HTTP 成功只表示数据库任务创建或入队，不表示复制完成。
- 调用方轮询到 `last_status` 不再是 `queued`/`running` 后，还需读取 SyncLog 判断细节。`completed` 也按非在途终态处理。
- `SyncLog.status` 保存每次执行的 `running/success/failed/cancelled`；取消和异常恢复也必须持久化，不能留下永久 running。
- repo 父任务的状态只表示发现/展开结果，子任务各自维护独立状态；父任务 success 不等于子任务全部成功。

### 5.4 同步进度与镜像元数据（估算）

skopeo 非 TTY 输出不暴露字节级进度，因此进度是**估算值**，实现分三部分：

1. **元数据探针**：同步开始前执行 `skopeo inspect`（默认变体的层数与大小）与 `skopeo inspect --raw`（OCI index 的平台列表与子清单 digest）。因 `copy --all` 复制**全部平台**，多架构源的层数/大小会对**所有子清单求和**（逐个 `inspect --raw <ref>@<digest>`，上限 24 个；任一失败则回退默认变体），与真实工作量对齐。探针各子调用 30s 总超时，失败返回 None，不阻断同步；探针流量不接入 `--src-proxy`（copy 专属 flag）。
2. **进度注册表**：`execution.py` 内存注册表按任务 ID 保存层数/大小/架构与已开始的层 digest 集合；`_output_cb` 解析 `Copying blob sha256:` 行并按 digest 去重（重试与多架构会重复打印）。`percent = started/total`，完成前封顶 99。执行结束即清理，不落库。
3. **速率显示**：`GET /api/tasks/stats` 附带 `network.rx_bps/tx_bps`——按网卡监控方式
   采样容器 `/proc/net/dev` 字节计数差分（排除 lo、重置钳零），得到部署级真实吞吐；
   任务级速率为滑窗估算，两者均在 UI 标注为估算值。
4. **API 暴露**：运行中任务在 `GET /api/tasks`、`GET /api/tasks/{id}` 响应挂可选 `sync_progress`（照 `children_stats` 先例）；SSE 行帧附带可选 `progress` 字段。UI 必须把由该数据推导的 ETA 标注为"约"，inspect 失败时优雅降级（不渲染进度条）。repo 父任务不参与（其进度来自 `children_stats`）。

---

## 6. 网络受限环境下的代理传递

### 6.1 两层代理配置

访问受限 Registry 时，MirrorX 同时支持全局环境代理与源/目标独立代理，二者职责不同：

```mermaid
flowchart TB
    subgraph 全局环境代理
        A[HTTP_PROXY / HTTPS_PROXY]
        B[NO_PROXY]
        A --> D[skopeo 继承进程环境]
        B --> D
    end

    subgraph 源与目标独立出口
        E[SKOPEO_SRC_PROXY] --> F[--src-proxy=...]
        G[SKOPEO_DEST_PROXY] --> H[--dest-proxy=...]
    end

    I[auth.json<br/>仅保存 Registry 凭据，不配置代理] --> K[--authfile=...]
    D --> K2[skopeo copy]
    F --> K2
    H --> K2
    K --> K2
```

- 未设置 `SKOPEO_SRC_PROXY` / `SKOPEO_DEST_PROXY` 时，不添加对应 flags，系统环境代理仍对两侧生效。
- 设置独立代理后，MirrorX 使用 skopeo 原生 `--src-proxy` / `--dest-proxy`，可让公网源与内网目标走不同出口。
- 代理配置是部署级环境变量，不是 `TaskCreate` 的 `source_proxy` / `target_proxy` 字段；旧示例中的这些字段不再使用。
- `auth.json` 只负责 Registry 鉴权，不是代理配置来源。使用前确认部署内 skopeo 版本支持相应 flags。

### 6.2 代理传递机制

```mermaid
sequenceDiagram
    participant API as FastAPI / Queue Runner
    participant EX as execute_sync
    participant SE as sync_engine
    participant ENV as os.environ
    participant K as skopeo subprocess

    Note over ENV: HTTP_PROXY/HTTPS_PROXY/NO_PROXY 与 SKOPEO_*_PROXY 由部署注入
    API->>EX: 统一队列分派
    EX->>SE: sync_image(...)
    SE->>SE: _build_skopeo_command()
    Note over SE: 非空配置转为 --src-proxy / --dest-proxy
    SE->>SE: _build_env() = os.environ.copy()
    SE->>K: create_subprocess_exec(cmd, env=env)
    K->>K: 按源/目标 flags 与全局环境选择出口
    K-->>SE: 输出流与退出码
    SE-->>EX: SyncResult
```

独立代理在命令构建阶段生效；全局环境变量由 `_build_env()` 原样继承。两条路径都集中在 `sync_engine.py`，不在 API controller 或任务 schema 中保存代理地址。

### 6.3 代理网络拓扑

```mermaid
flowchart LR
    subgraph 内网环境
        A[MirrorX / skopeo]
        SP[Source Proxy]
        DP[Destination Proxy<br/>可选]
        H[内网 Harbor]
    end

    subgraph 防火墙与公网
        C[企业防火墙]
        D[docker.io / gcr.io / quay.io]
    end

    A -->|--src-proxy| SP
    SP --> C --> D
    A -->|--dest-proxy 可选| DP --> H
    A -->|目标直连时无 dest flag| H
```

### 6.4 代理配置最佳实践

| 场景 | 配置方式 | 示例 |
|---|---|---|
| **全局源/目标代理** | Docker/K8s/系统环境变量 | `HTTPS_PROXY=http://proxy:8080` |
| **源独立出口** | 部署环境变量转 skopeo flag | `SKOPEO_SRC_PROXY=http://10.0.0.1:8080` |
| **目标独立出口** | 部署环境变量转 skopeo flag | `SKOPEO_DEST_PROXY=http://10.0.0.2:8080` |
| **排除内网 Registry** | 全局环境变量 | `NO_PROXY=localhost,10.*,harbor.local` |
| **Kubernetes** | ConfigMap/Secret + env 或 envFrom | 见 `k8s/allinone-deployment.yaml` 与 `docs/RELIABILITY.md` |

### 6.5 TLS 验证在代理环境下的处理

```mermaid
flowchart TB
    subgraph 源Registry-TLS
        A[docker.io]
        A --> B[公网证书<br/>需要验证]
    end

    subgraph 代理层
        C[HTTP Proxy]
        C --> D[代理证书<br/>可能需要跳过]
    end

    subgraph 目标Registry-内网
        E[harbor.local]
        E --> F[自签名证书<br/>跳过验证]
    end

    subgraph MirrorX配置
        G[src_tls_verify: true]
        H[dest_tls_verify: false]
    end

    A --> C --> MirrorX
    MirrorX --> E
    G --> B
    H --> F
```

**配置建议**：

| Registry 类型 | TLS 验证 | 原因 |
|---|---|---|
| 公网 Docker Hub | `true` | 公网 CA 证书可信 |
| 公网 GCR/Quay | `true` | 公网 CA 证书可信 |
| 内网 Harbor | `false` | 自签名证书，无法验证 |
| 测试环境 Registry | `false` | 开发便利性 |

---

## 7. 数据模型设计

### 7.1 实体关系图

```mermaid
erDiagram
    SyncTask ||--o{ SyncLog : "执行历史"
    
    SyncTask {
        int id PK
        string source_image
        string target_image
        string schedule
        string task_type
        string status
        bool src_tls_verify
        bool dest_tls_verify
        datetime last_run_time
        string last_status
        datetime created_at
        datetime updated_at
    }
    
    SyncLog {
        int id PK
        int task_id FK
        datetime started_at
        datetime finished_at
        string status
        text output
        text error
    }
```

### 7.2 字段详解

#### SyncTask 表

| 字段 | 类型 | 说明 | 索引 |
|---|---|---|---|
| `id` | INTEGER | 主键自增 | PK |
| `source_image` | VARCHAR(500) | 源镜像引用 | - |
| `target_image` | VARCHAR(500) | 目标镜像引用 | - |
| `schedule` | VARCHAR(100) | Cron 表达式（once 类型为空） | - |
| `task_type` | VARCHAR(20) | scheduled / once / repo | IDX |
| `status` | VARCHAR(20) | active / paused / completed | IDX |
| `src_tls_verify` | BOOLEAN | 源 Registry TLS 验证 | - |
| `dest_tls_verify` | BOOLEAN | 目标 Registry TLS 验证 | - |
| `last_run_time` | DATETIME | 最后执行时间 | - |
| `last_status` | VARCHAR(20) | success / failed / running / queued / cancelled | - |
| `source_repo` | VARCHAR(500) | 仓库同步源（如 quay.io/ascend/vllm-ascend），repo 类型必填 | - |
| `target_repo` | VARCHAR(500) | 仓库同步目标前缀，源相对路径会拼接其后，repo 类型必填 | - |
| `repo_scope` | VARCHAR(20) | image（单镜像全部标签）/ namespace（命名空间下全部镜像） | - |
| `tag_filter` | VARCHAR(200) | 可选正则，过滤标签 | - |
| `parent_id` | INTEGER | 仓库同步任务展开出的子任务指向父任务 | IDX |
| `created_at` | DATETIME | 创建时间 | - |
| `updated_at` | DATETIME | 更新时间 | - |

#### SyncLog 表

| 字段 | 类型 | 说明 | 索引 |
|---|---|---|---|
| `id` | INTEGER | 主键自增 | PK |
| `task_id` | INTEGER | 关联任务 | FK + IDX |
| `started_at` | DATETIME | 开始时间 | - |
| `finished_at` | DATETIME | 结束时间 | - |
| `status` | VARCHAR(20) | running / success / failed | - |
| `output` | TEXT | Skopeo 输出日志 | - |
| `error` | TEXT | 错误信息 | - |

### 7.3 状态枚举

```mermaid
classDiagram
    class TaskStatus {
        ACTIVE
        PAUSED
        COMPLETED
    }
    
    class TaskType {
        SCHEDULED
        ONCE
        REPO
    }
    
    class LogStatus {
        RUNNING
        SUCCESS
        FAILED
        CANCELLED
    }
    
    TaskStatus -- TaskType
    TaskType -- SyncTask
    LogStatus -- SyncLog
```

### 7.4 仓库同步任务（task_type = repo）

按 Cron 定时全量同步一个仓库（`quay.io/ascend/vllm-ascend` 的全部标签，或
`quay.io/ascend` 命名空间下的全部镜像）。触发时由 producer
（`app/features/sync/repo_sync.py`）执行：

1. **防堆积门控**：若存在该父任务的在途子任务（queued/running）则跳过本次触发。
2. **发现**（`app/features/sync/discovery.py`）：scope=image 用 `skopeo list-tags`；
   scope=namespace 对 quay.io 用 Quay API v1，对其他 registry 用
   Docker Registry v2 `/_catalog` + 前缀过滤。
3. **增量对比**：对每个源仓库调用目标侧 `skopeo list-tags`，目标已存在的标签跳过。
4. **展开**：为每个缺失标签创建一个 `once` 子任务（last_status='queued'、
   parent_id=父任务），子任务流入排队器（3 并发、独立日志/重试/webhook/可取消）。

父任务 `last_status` 表示最近一次展开的结果；子任务状态各自独立。
队列运行器按 task_type 分派：repo → producer，其余 → execute_sync。
支持 `GET /api/tasks?parent_id=N` 过滤查看子任务；删除父任务会级联取消/删除子任务。

---

## 8. API 接口设计

### 8.1 RESTful API 规范

```mermaid
flowchart LR
    subgraph CRUD操作
        A[POST /api/tasks]
        B[GET /api/tasks]
        C[GET /api/tasks/:id]
        D[PUT /api/tasks/:id]
        E[DELETE /api/tasks/:id]
    end

    subgraph 队列与批处理
        F[POST /api/tasks/:id/run]
        F2[POST /api/tasks/:id/cancel]
        G[POST /api/tasks/:id/pause]
        H[POST /api/tasks/:id/resume]
        I[POST /api/tasks/batch-run]
        I2[POST /api/tasks/batch<br/>batch-delete / batch-cancel]
    end

    subgraph 日志与仓库子任务
        J[GET /api/tasks/:id/logs]
        K[GET /api/tasks/:id/logs/stream]
        K2[GET /api/tasks?parent_id=N]
        K3[POST /api/tasks/:id/children/cancel<br/>children/delete]
    end

    subgraph Agent与工具接口
        L[GET /api/tasks/cron/describe]
        O[POST /api/agent/import]
        P[GET /api/agent/status/:id]
        Q[GET /api/agent/health]
    end

    subgraph 服务发现与健康检查
        R[GET /api]
        S[GET /openapi.json<br/>/docs /redoc]
        M[GET /api/health]
        N[GET /api/ready]
    end
```

`/api` 返回当前版本及部署相对链接。OpenAPI、Swagger UI 与 ReDoc 位于服务根路径，不是 `/api/openapi.json`。Web 部署同时提供 `/llms.txt` 短导航和 `/llms-full.txt` 完整 Agent 指南。

### 8.2 接口详细规格

#### 8.2.1 创建任务

```mermaid
sequenceDiagram
    participant C as Client
    participant API as FastAPI
    participant S as Service
    participant DB as SQLite
    participant SC as Scheduler

    C->>API: POST /api/tasks
    Note over C,API: Body: TaskCreate schema
    
    API->>S: create_task(data)
    S->>S: 验证 Cron 表达式
    S->>DB: INSERT SyncTask
    DB-->>S: 返回 task
    
    alt scheduled/repo + active + 非空 Cron
        S->>SC: add_job(task.id, task.schedule)
    end

    alt active once，或无 Cron 的 active repo
        S->>DB: last_status=queued（仅入队一次）
    end

    S-->>API: TaskResponse
    API-->>C: 201 Created（不表示同步完成）
```

创建接口不在请求线程中执行 skopeo。普通 active `once` 与无 Cron 的 active `repo` 创建后入队；有 Cron 的 active `scheduled`/`repo` 注册调度，触发时仍只入队。常规任务的 `src_tls_verify`/`dest_tls_verify` 默认均为 `true`。

**请求示例**：

```json
{
  "source_image": "docker.io/library/nginx:latest",
  "target_image": "harbor.local/library/nginx:latest",
  "schedule": "0 2 * * *",
  "task_type": "scheduled",
  "status": "active",
  "src_tls_verify": true,
  "dest_tls_verify": false
}
```

#### 8.2.2 分页查询

```mermaid
sequenceDiagram
    participant C as Client
    participant API as FastAPI
    participant S as Service
    participant R as Repository
    participant DB as SQLite

    C->>API: GET /api/tasks?skip=0&limit=50&status=active&search=nginx
    API->>S: list_tasks(skip, limit, status, search)
    S->>R: list(...)
    R->>DB: SELECT with WHERE + OFFSET + LIMIT
    DB-->>R: rows + count
    R-->>S: (items, total)
    S-->>API: PaginatedTasks
    API-->>C: 200 OK with JSON
```

**响应格式**：

```json
{
  "items": [
    {
      "id": 1,
      "source_image": "docker.io/library/nginx:latest",
      "target_image": "harbor.local/library/nginx:latest",
      "schedule": "0 2 * * *",
      "task_type": "scheduled",
      "status": "active",
      "src_tls_verify": true,
      "dest_tls_verify": false,
      "last_run_time": "2026-04-20T02:00:00Z",
      "last_status": "success",
      "created_at": "2026-04-19T10:00:00Z",
      "updated_at": "2026-04-20T02:00:00Z"
    }
  ],
  "total": 100,
  "skip": 0,
  "limit": 50
}
```

默认列表只返回 `parent_id IS NULL` 的顶层任务；`GET /api/tasks?parent_id=N` 查询 repo 子任务。还支持 `last_status`、`task_type`（可逗号分隔）和镜像/仓库 `search` 过滤。repo 父任务响应可带 `children_stats`，但它只是聚合计数，仍需检查各子任务终态和日志。

#### 8.2.3 实时日志流 (SSE)

```mermaid
sequenceDiagram
    participant C as Client (Browser)
    participant API as FastAPI
    participant BUF as Stream Buffer
    participant K as skopeo

    C->>API: GET /api/tasks/:id/logs/stream
    API-->>C: 200 OK (text/event-stream)
    Note over C,API: SSE 连接建立

    API->>BUF: 等待 Buffer 创建
    Note over API: 最多等待 30 秒

    loop 实时推送
        K-->>BUF: 输出行
        BUF-->>API: 新行可用
        API-->>C: data: {"line": "...", "task_id": N}
    end

    BUF-->>API: Buffer 清除
    API-->>C: data: {"done": true, "task_id": N}
    Note over C,API: SSE 连接关闭；done 不表示同步成功
```

未运行任务的连接最多等待约 30 秒，随后也可能直接返回 `done`。客户端收到 `done` 后必须再查询任务终态；完整输出以持久化日志 `GET /api/tasks/:id/logs?limit=...` 为准。SSE 生成器只在 `_stream_lock` 下快照缓冲区，不得跨 `yield`、`await` 或数据库调用持锁。

### 8.3 错误响应格式

```mermaid
flowchart TB
    subgraph 错误类型
        A[MirrorXError]
        A --> B[TaskNotFoundError]
        A --> C[InvalidCronError]
        A --> D[TaskAlreadyPausedError]
        A --> E[SkopeoNotFoundError]
    end

    subgraph 响应格式
        F[JSON Response]
        F --> G[error.code]
        F --> H[error.message]
        F --> I[error.details]
        F --> J[request_id]
    end

    A --> F
```

**错误响应示例**：

```json
{
  "error": {
    "code": "TASK_NOT_FOUND",
    "message": "Task 123 not found",
    "details": {
      "task_id": 123
    }
  },
  "request_id": "abc12345"
}
```

FastAPI 框架自身的 404 和请求校验 422 仍可能返回标准 `{"detail": ...}`，而不是上述 envelope。调用方必须同时支持两种格式。所有响应通过 `X-Request-ID` 返回调用方提供或服务端生成的请求 ID；MirrorX envelope 内的 `request_id` 与该响应头一致。批处理的逐项 `error` 字符串位于 HTTP 200/201 成功响应内，是另一种部分成功语义，不应误判为整个请求失败。

### 8.4 Agent API 与自动化契约

Agent API 保留简化入口 `POST /api/agent/import`，并提供 `GET /api/agent/status/{task_id}`、`GET /api/agent/health`：

- `images` 每次 1–100 项；`execute=true` 在创建阶段将每个 active once 任务**只入队一次**，`false` 创建 active 但不入队的任务。
- 每项响应都有 `success` 和 `queued`。前者只表示创建成功，后者只表示异步入队；二者都不是同步完成。批处理可部分成功，必须检查 `failed_count` 和 `results[]`。
- 默认 `target_registry=registry.example.com/your-project` 是占位值，生产调用必须显式覆盖。Agent 导入的源/目标 TLS 验证默认都跳过（`false`）；常规任务 API 默认均为 `true`。
- 轮询直到 `last_status` 离开 `queued`/`running`，再检查 `success/failed/cancelled/completed` 与持久化日志。repo 父任务还需轮询 `parent_id` 子任务。
- `/api/tasks/batch`、`batch-delete`、`batch-cancel` 均保留逐项结果；HTTP 层成功不遮蔽部分失败。

完整请求示例、SSE/取消/批处理细节和故障处理只维护在 `/llms-full.txt`（源文件 [`../frontend/public/llms-full.txt`](../frontend/public/llms-full.txt)），本节不复制另一份 Agent 完整指南。字段级定义以 `/openapi.json` 为权威。

---

## 9. 部署方案

### 9.1 Docker 部署

```mermaid
flowchart TB
    subgraph Dockerfile构建
        A[Stage 1: Frontend]
        B[node:20-alpine]
        B --> C[npm install]
        C --> D[npm run build]
        D --> E[dist/ 静态文件]
        
        F[Stage 2: Final]
        G[quay.io/skopeo/stable]
        G --> H[安装 Python/nginx]
        H --> I[复制 backend/]
        I --> J[复制 frontend dist/]
        J --> K[配置 nginx]
        K --> L[创建 /app/data]
        L --> M[复制 start.sh]
    end

    A --> E --> F --> M
```

**启动流程**：

```mermaid
sequenceDiagram
    participant SH as start.sh
    participant A as Alembic
    participant U as uvicorn
    participant N as nginx

    SH->>A: alembic upgrade head
    Note over A: 数据库迁移
    
    SH->>U: uvicorn app.main:app --host 127.0.0.1 --port 8000 &
    Note over U: 后台运行
    
    SH->>N: exec nginx -g "daemon off;"
    Note over N: 前台运行（主进程）
    
    loop 健康监控
        SH->>U: kill -0 $PID
        Note over SH: 每 2 秒检查
    end
    
    Note over SH: 收到 SIGTERM
    SH->>U: kill $PID
    SH->>N: nginx -s stop
```

### 9.2 Kubernetes 部署

```mermaid
flowchart TB
    subgraph Namespace
        A[mirrorx namespace]
    end

    subgraph ConfigMap
        B[mirrorx-config]
        B --> C[DB_PATH]
        B --> D[LOG_LEVEL]
        B --> E[HTTP_PROXY]
    end

    subgraph Secret
        F[mirrorx-secret]
        F --> G[WEBHOOK_URL]
        
        H[mirrorx-auth]
        H --> I[auth.json]
    end

    subgraph Deployment
        J[Pod replica=1]
        J --> K[nginx :80]
        J --> L[uvicorn :8000]
        J --> M[skopeo]
        
        N[volumeMounts]
        N --> O[hostPath data]
        N --> P[Secret auth]
    end

    subgraph Service
        Q[ClusterIP :80]
    end

    subgraph Ingress
        R[mirrorx.local]
    end

    A --> B --> J
    A --> F --> J
    A --> H --> J
    J --> Q --> R
```

**关键配置点**：

| 配置项 | 说明 |
|---|---|
| `replicas: 1` | SQLite 单写入者限制 |
| `strategy: Recreate` | 确保 Pod 重建后才启动新 Pod |
| `hostPath` | 数据持久化到宿主机 |
| `livenessProbe` | `/health`（亦有 `/api/health`）端点检测进程存活 |
| `readinessProbe` | `/api/ready` 检查数据库、Scheduler 与 skopeo；degraded 返回 503 |
| `envFrom` | ConfigMap + Secret 批量注入 |

### 9.3 部署模式对比

```mermaid
quadrantChart
    title 部署模式适用场景
    x-axis 简单 --> 复杂
    y-axis 单机 --> 集群
    quadrant-1 推荐
    quadrant-2 可选
    quadrant-3 开发用
    quadrant-4 需定制
    开发模式: [0.1, 0.1]
    Docker单容器: [0.3, 0.3]
    K8s单副本: [0.6, 0.6]
    K8s多副本: [0.9, 0.9]
```

| 模式 | 适用场景 | 数据存储 | 资源需求 |
|---|---|---|---|
| **开发模式** | 本地开发测试 | `data/sync.db` | 低 |
| **Docker 单容器** | 单服务器生产环境 | Docker Volume | 512MB+ |
| **K8s 单副本** | K8s 集群集成 | hostPath PVC | 256MB-1GB |
| **K8s 多副本** | 高可用需求（需改用 PostgreSQL） | PVC + PostgreSQL | 2GB+ |

---

## 10. 安全设计

当前管理 API（包括 Agent API）**没有用户认证或授权**。CORS、安全头和 Registry `auth.json` 都不能替代管理面鉴权；生产/共享环境必须在可信网关或 Ingress 层认证，并用网络策略限制来源。单副本约束也属于安全与一致性边界，不能靠增加副本扩展队列或限流状态。

### 10.1 安全架构

```mermaid
flowchart TB
    subgraph 网络安全
        A[CORS 限制]
        B[Rate Limiting]
        C[Request ID 追踪]
    end

    subgraph 应用安全
        D[安全头注入]
        E[Pydantic 验证]
        F[异常隐藏]
    end

    subgraph 数据安全
        G[Secret 存储]
        H[auth.json 权限]
        I[SQLite 文件权限]
    end

    A --> A1[allow_origins 配置]
    B --> B1[默认 600 req/min/IP]
    C --> C1[X-Request-ID]
    D --> D1[X-Frame-Options]
    D --> D2[X-Content-Type-Options]
    E --> E1[输入验证]
    F --> F1[500 错误不暴露堆栈]
    G --> G1[K8s Secret]
    H --> H1[readOnly: true]
    I --> I1[600 权限]
```

### 10.2 安全头配置

| 头部 | 值 | 作用 |
|---|---|---|
| `X-Frame-Options` | SAMEORIGIN | 防止 Clickjacking |
| `X-Content-Type-Options` | nosniff | 防止 MIME 类型嗅探 |
| `X-XSS-Protection` | 1; mode=block | XSS 过滤（浏览器支持时） |
| `Referrer-Policy` | strict-origin-when-cross-origin | 控制 Referrer 信息 |
| `X-Request-ID` | UUID | 请求追踪 |

### 10.3 Rate Limiting 机制

```mermaid
flowchart LR
    subgraph 请求到达
        A[Client IP]
        B[检查时间窗口]
    end

    subgraph 滑动窗口
        C[60秒窗口]
        D[移除过期记录]
        E[计数当前请求]
    end

    subgraph 结果判断
        F{count >= 600?}
        F -- 是 --> G[返回 429]
        F -- 否 --> H[记录请求时间]
        H --> I[继续处理]
    end

    A --> B --> C --> D --> E --> F
```

默认阈值为 **600 请求/客户端 IP/滚动 60 秒**，可通过 `RATE_LIMIT_REQUESTS_PER_MINUTE` 调整。`/api/health`、`/api/ready`、`/health` 豁免；其余任务和 Agent 接口计入。超限返回 HTTP 429、MirrorX `RATE_LIMITED` envelope、`Retry-After: 60` 与 `X-Request-ID`。限流状态保存在单进程内存中，不能视为多副本共享限流。

### 10.4 认证配置安全

```json
// auth.json (K8s Secret)
{
  "auths": {
    "docker.io": {
      "auth": "base64(username:password)"
    },
    "harbor.local": {
      "auth": "base64(username:password)"
    }
  }
}
```

**安全建议**：

1. ✅ 使用 K8s Secret 存储 auth.json
2. ✅ `readOnly: true` 挂载认证文件
3. ✅ 定期轮换 Registry 密码
4. ❌ 不要将 auth.json 提交到 Git

---

## 11. 可观测性

### 11.1 健康检查

```mermaid
flowchart TB
    subgraph /api/health
        A[Liveness Probe]
        A --> B[status: ok]
        A --> C[version: 1.0.0]
    end

    subgraph /api/ready
        D[Readiness Probe]
        D --> E[检查数据库]
        D --> F[检查调度器]
        D --> G[检查 Skopeo]
        
        E --> E1[SELECT 1]
        F --> F1[scheduler.running]
        G --> G1[shutil.which]
        
        D --> H{全部 OK?}
        H -- 是 --> I[status: ok, 200]
        H -- 否 --> J[status: degraded, 503]
    end
```

### 11.2 日志记录

```mermaid
flowchart LR
    subgraph 日志级别
        A[DEBUG]
        B[INFO]
        C[WARNING]
        D[ERROR]
    end

    subgraph 日志内容
        E[结构化 JSON]
        F[请求 ID]
        G[任务 ID]
        H[时间戳]
    end

    subgraph 关键事件
        I[任务创建/更新]
        J[同步开始/结束]
        K[重试触发]
        L[Webhook 发送]
        M[错误异常]
    end

    A --> E --> I
    B --> F --> J
    C --> G --> K
    D --> H --> M
```

### 11.3 Webhook 告警

```mermaid
sequenceDiagram
    participant E as execute_sync
    participant H as HTTP Client
    participant W as Webhook Server

    Note over E: 同步失败
    
    E->>H: POST WEBHOOK_URL
    Note over E,H: Body: JSON payload
    
    H->>W: HTTP POST
    W-->>H: Response
    
    alt 成功
        H-->>E: status < 400
        E->>E: logger.info
    else 失败
        H-->>E: status >= 400 或超时
        E->>E: logger.error
    end
```

**Webhook Payload 格式**：

```json
{
  "event": "sync_failed",
  "task_id": 1,
  "source_image": "docker.io/library/nginx:latest",
  "target_image": "harbor.local/library/nginx:latest",
  "error": "Error: connection refused",
  "time": "2026-04-20T02:00:00Z"
}
```

---

## 附录

### A. Cron 表达式示例

| 表达式 | 说明 |
|---|---|
| `0 2 * * *` | 每天 2:00 AM |
| `0 */6 * * *` | 每 6 小时 |
| `0 9 * * 1-5` | 工作日 9:00 AM |
| `*/30 * * * *` | 每 30 分钟 |
| `0 0 1 * *` | 每月 1 日 0:00 |

### B. Skopeo 命令示例

```bash
# 基础同步
skopeo copy --all docker://nginx:latest docker://harbor.local/nginx:latest

# 带重试
skopeo copy --retry-times 3 --retry-delay 10s \
  docker://nginx:latest docker://harbor.local/nginx:latest

# 跳过 TLS
skopeo copy --src-tls-verify=false --dest-tls-verify=false \
  docker://nginx:latest docker://harbor.local/nginx:latest

# 使用认证
skopeo copy --authfile=/etc/skopeo/auth.json \
  docker://nginx:latest docker://harbor.local/nginx:latest

# 并行层传输
skopeo copy --image-parallel-copies=3 \
  docker://nginx:latest docker://harbor.local/nginx:latest
```

### C. 常见错误码

| 错误码 | HTTP Status | 说明 |
|---|---|---|
| `TASK_NOT_FOUND` | 404 | 任务不存在 |
| `INVALID_CRON` | 400 | Cron 表达式无效 |
| `TASK_ALREADY_PAUSED` | 400 | 任务已暂停 |
| `TASK_ALREADY_ACTIVE` | 400 | 任务已激活 |
| `TASK_CANNOT_RUN` | 400 | 任务无法执行（如已完成单次任务） |
| `SKOPEO_NOT_FOUND` | 500 | Skopeo 未安装 |
| `SYNC_TIMEOUT` | 500 | 同步超时 |
| `SYNC_FAILED` | 500 | 同步失败 |
| `RATE_LIMITED` | 429 | 请求限流 |
| `INTERNAL_ERROR` | 500 | 内部错误 |

---

**文档结束**