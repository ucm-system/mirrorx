# MirrorX 系统设计文档

## 文档概述

| 项目信息 | |
|---|---|
| **项目名称** | MirrorX - Container Image Sync System |
| **版本** | 1.0.0 |
| **文档状态** | 正式发布 |
| **编写日期** | 2026-04-20 |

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

| 求类别 | 需求描述 | 优先级 |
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
        C[手动触发执行]
        D[查看同步日志]
        E[暂停/恢复任务]
    end

    subgraph 系统响应
        A --> F[验证配置并入库]
        B --> G[注册到调度器]
        C --> H[立即执行同步]
        D --> I[返回历史记录]
        E --> J[更新调度状态]
    end

    subgraph 后台处理
        G --> K[Cron 触发同步]
        K --> L[调用 Skopeo]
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
| **并发能力** | 10 任务 | 同时执行的最大同步任务数 |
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
        D[代理配置支持]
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

    D --> D1[环境变量代理]
    D --> D2[Per-Registry 代理]
    D --> D3[网络穿透能力]

    E --> E1[--src-tls-verify]
    E --> E2[--dest-tls-verify]
    E --> E3[内网自签名证书]

    F --> F1[--authfile]
    F --> F2[JSON 认证文件]
    F --> F3[多 Registry 配置]
```

**选型结论**：Skopeo 是唯一同时满足以下需求的工具：

1. ✅ **Daemonless** - 可在容器内直接运行，无 Docker Daemon 依赖
2. ✅ **代理支持** - 通过环境变量或命令行参数配置 HTTP 代理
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
| **React** | 18+ | 组件化开发、Hooks 状态管理 |
| **Vite** | 5+ | 快速构建、HMR 开发体验 |
| **无状态管理库** | - | 单页面应用，useState 足够 |
| **无路由库** | - | 单页面，无多路由需求 |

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
        SPA[React SPA]
        API[FastAPI :8000]
        Scheduler[APScheduler]
    end

    subgraph 数据层
        SQLite[SQLite sync.db]
    end

    subgraph 执行层
        Skopeo[skopeo subprocess]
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
    API --> Scheduler
    Scheduler --> API
    
    API -->|execute_sync| Skopeo
    Skopeo --> SrcRegistry
    Skopeo --> DestRegistry
    
    API -->|失败通知| Webhook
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
    participant E as execute_sync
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

    Note over S: Cron 触发
    S->>E: execute_sync(task_id)
    E->>D: 更新 last_status=running
    E->>K: subprocess skopeo copy
    K-->>E: 输出流
    E->>D: 创建 SyncLog
    alt 同步失败
        E->>W: POST Webhook
    end
    E->>D: 更新 last_status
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
        SC[scheduler.py<br/>调度管理]
        EX[execution.py<br/>同步执行]
    end

    subgraph 基础层
        DB[database.py<br/>数据库连接]
        RP[repository.py<br/>数据访问]
        SE[sync_engine.py<br/>Skopeo封装]
        CF[config.py<br/>配置管理]
        ER[errors.py<br/>错误定义]
    end

    M --> C --> SV --> RP --> DB
    SV --> SC --> EX --> SE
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
    CleanStale --> StartScheduler: 启动调度器
    StartScheduler --> Running: 服务运行
    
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

#### 4.2.2 scheduler.py - 调度管理

```mermaid
flowchart LR
    subgraph 调度生命周期
        A[start_scheduler] --> B[restore_jobs]
        B --> C[加载 active 任务]
        C --> D[注册 CronTrigger]
    end

    subgraph 任务触发
        D --> E[Cron 时间到达]
        E --> F[_sync_and_log_wrapper]
        F --> G[asyncio.run]
        G --> H[execute_sync]
    end

    subgraph 调度管理
        I[add_job] --> J[注册新任务]
        K[remove_job] --> L[移除任务]
        M[resume_job] --> N[恢复任务]
    end
```

**核心设计点**：

1. **APScheduler 的同步特性**：
   - `BackgroundScheduler` 调用同步函数
   - 使用 `asyncio.run()` 包装异步 `execute_sync`

2. **任务恢复机制**：
   - 服务启动时从数据库加载所有 `active` 状态任务
   - 跳过 `once` 类型任务（单次任务不参与调度）

3. **优雅关闭**：
   - 等待正在执行的任务完成
   - 使用 `_running_tasks` 集合跟踪执行状态

#### 4.2.3 execution.py - 同步执行（核心）

```mermaid
flowchart TB
    A[execute_sync] --> B[加载任务配置]
    B --> C[创建 Stream Buffer]
    C --> D[更新状态 running]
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

`execution.py` 是同步逻辑的**唯一实现**，被以下场景调用：

| 调用方 | 场景 | 参数 |
|---|---|---|
| scheduler.py | Cron 定时触发 | `force=False` |
| controller.py | 手动执行 | `force=True` |
| controller.py | 批量执行 | `force=False` |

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
    participant E as execute_sync
    participant SE as sync_engine
    participant K as skopeo subprocess
    participant R1 as 源 Registry
    participant R2 as 目标 Registry
    participant D as SQLite
    participant W as Webhook
    participant SSE as SSE Stream

    S->>E: execute_sync(task_id)
    E->>D: 查询 SyncTask
    E->>D: last_status = running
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

```mermaid
stateDiagram-v2
    [*] --> active: 创建任务
    active --> paused: pause_task
    paused --> active: resume_task
    active --> running: 执行开始
    running --> success: 同步成功
    running --> failed: 同步失败
    success --> active: 下次调度
    failed --> active: 下次调度
    active --> completed: once类型执行后
    completed --> [*]: 生命周期结束

    note right of running
        last_status 字段记录
        同时创建 SyncLog
    end note
```

---

## 6. 网络受限环境下的代理传递

### 6.1 代理配置方案

在企业内网环境中，访问公网 Registry 通常需要通过 HTTP 代理。MirrorX 提供三种代理配置方式：

```mermaid
flowchart TB
    subgraph 方案一-环境变量
        A[HTTP_PROXY]
        B[HTTPS_PROXY]
        C[NO_PROXY]
        A --> D[全局代理]
        B --> D
        C --> E[排除地址]
    end

    subgraph 方案二-K8s ConfigMap
        F[Deployment envFrom]
        F --> G[ConfigMap]
        G --> H[HTTP_PROXY: proxy:8080]
    end

    subgraph 方案三-Registry认证文件
        I[auth.json]
        I --> J[特定 Registry 代理]
    end

    D --> K[Skopeo subprocess]
    H --> K
    J --> K
```

### 6.2 代理传递机制

```mermaid
sequenceDiagram
    participant API as FastAPI
    participant SE as sync_engine
    participant ENV as os.environ
    participant K as skopeo subprocess

    Note over ENV: 系统环境变量已设置
    ENV --> API: HTTP_PROXY=http://proxy:8080
    ENV --> API: HTTPS_PROXY=http://proxy:8080
    ENV --> API: NO_PROXY=localhost,10.*

    API->>SE: sync_image(...)
    SE->>SE: _build_env()
    Note over SE: os.environ.copy()
    SE->>K: subprocess.Popen(env=env)
    
    K->>K: 检查 HTTP_PROXY
    K->>K: 通过代理连接 Registry
    Note over K: 代理处理 TLS
    
    K-->>SE: 输出流
    SE-->>API: SyncResult
```

**关键代码实现**：

```python
# sync_engine.py
def _build_env() -> dict[str, str]:
    """Build environment variables for the subprocess.
    
    Uses the system's existing environment variables (including HTTP_PROXY,
    HTTPS_PROXY, NO_PROXY, etc.). No proxy manipulation is done here.
    In K8s, set proxy env vars on the Deployment.
    """
    return os.environ.copy()
```

### 6.3 代理网络拓扑

```mermaid
flowchart LR
    subgraph 内网环境
        A[MirrorX 服务]
        B[HTTP Proxy]
    end

    subgraph 防火墙
        C[企业防火墙]
    end

    subgraph 公网
        D[docker.io]
        E[gcr.io]
        F[quay.io]
    end

    A -->|HTTPS_PROXY| B
    B -->|允许端口| C
    C -->|白名单域名| D
    C -->|白名单域名| E
    C -->|白名单域名| F
```

### 6.4 代理配置最佳实践

| 场景 | 配置方式 | 示例 |
|---|---|---|
| **Docker Compose** | `environment` 指定 | `HTTP_PROXY: http://proxy:8080` |
| **Kubernetes** | ConfigMap + envFrom | 见 `k8s/allinone-deployment.yaml` |
| **开发环境** | 系统环境变量 | `export HTTP_PROXY=http://proxy:8080` |
| **NO_PROXY** | 排除内网 Registry | `NO_PROXY=localhost,10.*,harbor.local` |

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

    subgraph 动作操作
        F[POST /api/tasks/:id/run]
        G[POST /api/tasks/:id/pause]
        H[POST /api/tasks/:id/resume]
        I[POST /api/tasks/batch-run]
    end

    subgraph 日志查询
        J[GET /api/tasks/:id/logs]
        K[GET /api/tasks/:id/logs/stream]
    end

    subgraph 工具接口
        L[GET /api/tasks/cron/describe]
        M[GET /api/health]
        N[GET /api/ready]
    end
```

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
    
    alt scheduled + active
        S->>SC: add_job(task.id, task.schedule)
    end
    
    alt task_type = once
        S->>S: asyncio.create_task(execute_sync)
    end
    
    S-->>API: TaskResponse
    API-->>C: 201 Created
```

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
    Note over C,API: SSE 连接关闭
```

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
| `livenessProbe` | `/health` 端点检测 |
| `readinessProbe` | `/health` 端点检测 |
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
    B --> B1[60 req/min]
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
        F{count >= 60?}
        F -- 是 --> G[返回 429]
        F -- 否 --> H[记录请求时间]
        H --> I[继续处理]
    end

    A --> B --> C --> D --> E --> F
```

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