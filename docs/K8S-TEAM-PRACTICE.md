# 小团队基于 Kubernetes 开发部署 Web 应用的实践总结

## 文档概述

| 信息 | |
|---|---|
| **适用场景** | 小团队（2-10人）快速迭代 Web 应用 |
| **技术栈** | 前端 React/Vue/Next.js + 后端 Python/Node.js |
| **部署目标** | Kubernetes 集群（单节点或多节点） |
| **核心原则** | 简化优先、渐进增强、运维自动化 |

---

## 目录

1. [引言与核心原则](#1-引言与核心原则)
2. [项目案例概览](#2-项目案例概览)
3. [应用架构设计](#3-应用架构设计)
4. [容器化最佳实践](#4-容器化最佳实践)
5. [Kubernetes 部署模式](#5-kubernetes-部署模式)
6. [配置管理与安全](#6-配置管理与安全)
7. [数据持久化策略](#7-数据持久化策略)
8. [定时任务处理](#8-定时任务处理)
9. [健康检查与可观测性](#9-健康检查与可观测性)
10. [开发运维一体化流程](#10-开发运维一体化流程)
11. [常见问题与解决方案](#11-常见问题与解决方案)
12. [附录：部署模板速查](#12-附录部署模板速查)

---

## 1. 引言与核心原则

### 1.1 小团队的特殊挑战

```mermaid
mindmap
  root((小团队挑战))
    资源有限
      无专职运维
      服务器数量少
      预算有限
    快速迭代
      频繁发布
      功能验证优先
      架构演进快
    简单可靠
      部署流程简单
      故障排查容易
      恢复速度快
    学习成本
      技术栈统一
      文档完善
      入门门槛低
```

### 1.2 云原生适配原则

小团队应用云原生实践，核心原则是**简化优先**：

```mermaid
quadrantChart
    title 小团队云原生实践优先级
    x-axis 简单 --> 复杂
    y-axis 低价值 --> 高价值
    quadrant-1 首选方案
    quadrant-2 进阶方案
    quadrant-3 避免使用
    quadrant-4 慎用方案
    单容器部署: [0.1, 0.9]
    SQLite本地存储: [0.2, 0.85]
    ConfigMap配置: [0.15, 0.75]
    hostPath持久化: [0.25, 0.7]
    多副本部署: [0.8, 0.8]
    PostgreSQL: [0.85, 0.9]
    Helm Charts: [0.7, 0.6]
    多Namespace隔离: [0.9, 0.5]
```

**黄金法则**：

| 原则 | 说明 | 示例 |
|---|---|---|
| **单一职责** | 一个容器只做一件事 | 前端+后端分离，或 All-in-One |
| **配置外置** | 不在镜像中硬编码配置 | ConfigMap + Secret |
| **状态最小化** | 尽量减少有状态组件 | SQLite 优于 PostgreSQL |
| **自动化优先** | 减少手动操作 | CronJob 定时同步 |
| **文档即代码** | 配置文件自描述 | README + YAML 注释 |

---

## 2. 项目案例概览

本文基于 4 个实际项目的部署经验总结：

### 2.1 项目对比表

| 项目 | MirrorX | GitHub Dashboard | HomePage | XPU Monitor |
|---|---|---|---|---|
| **类型** | 镜像同步系统 | GitHub 统计看板 | 团队导航页 | NPU/GPU 监控 |
| **前端** | React SPA | Next.js 16 | Vanilla JS + Tailwind | HTML + SSE |
| **后端** | Python FastAPI | Next.js API Routes | Node.js Express | Python Flask |
| **数据库** | SQLite | SQLite (libsql) | JSON 文件 | JSON 文件 |
| **部署模式** | All-in-One | All-in-One | All-in-One | 单容器 |
| **副本数** | 1 | 1 | 1 | 1 |
| **特殊组件** | Skopeo | CronJob | - | SSH 远程连接 |

### 2.2 架构模式演进

```mermaid
flowchart LR
    subgraph 传统架构
        A1[前端容器]
        A2[后端容器]
        A3[数据库容器]
        A4[Redis容器]
        A1 --> A2 --> A3
        A2 --> A4
    end

    subgraph 简化架构-推荐
        B1[All-in-One容器]
        B2[SQLite/JSON]
        B1 --> B2
    end

    subgraph 进阶架构
        C1[前端容器]
        C2[后端容器]
        C3[PostgreSQL]
        C1 --> C2 --> C3
    end

    A1 -.->|简化| B1
    B1 -.->|需求增长| C1
```

---

## 3. 应用架构设计

### 3.1 All-in-One 架构模式

对于小团队，**All-in-One（一体化）** 架构是最佳选择：

```mermaid
flowchart TB
    subgraph All-in-One容器
        A[Web Server<br/>nginx/Node]
        B[App Server<br/>FastAPI/Express]
        C[数据存储<br/>SQLite/JSON]
        D[静态文件<br/>React/Vue Build]
        
        A --> B
        A --> D
        B --> C
    end

    subgraph 外部访问
        E[用户浏览器]
        F[Ingress]
    end

    E --> F --> A
```

**优势分析**：

| 维度 | All-in-One | 分离架构 |
|---|---|---|
| **镜像数量** | 1 | 2-4 |
| **Pod 数量** | 1 | 2-4 |
| **网络通信** | 内部 | 跨容器 |
| **部署复杂度** | 低 | 中高 |
| **运维成本** | 低 | 中高 |
| **调试难度** | 低 | 中 |
| **扩展性** | 受限 | 好 |

### 3.2 数据存储策略

```mermaid
flowchart TB
    subgraph 轻量存储
        A[SQLite]
        B[JSON文件]
        C[内存缓存]
    end

    subgraph 适用场景
        D[数据量 < 10GB]
        E[单写入者]
        F[读写比 > 10:1]
    end

    subgraph 中量存储
        G[PostgreSQL]
        H[MySQL]
    end

    subgraph 适用场景2
        I[多副本部署]
        J[复杂查询]
        K[事务需求]
    end

    A --> D --> E --> F
    G --> I --> J --> K
```

**SQLite 在 K8s 中的正确使用**：

```yaml
# 关键配置
spec:
  replicas: 1              # SQLite 单写入者，必须单副本
  strategy:
    type: Recreate         # 确保旧 Pod 完全删除后创建新 Pod
  volumes:
    - name: data
      hostPath:            # 使用 hostPath 保证数据持久化
        path: /mnt/data/app
        type: DirectoryOrCreate
```

### 3.3 API 设计原则

```mermaid
sequenceDiagram
    participant U as 用户
    participant F as 前端
    participant B as 后端 API
    participant D as 数据存储

    U->>F: 页面交互
    F->>B: RESTful API
    B->>D: 查询/写入
    D-->>B: 数据
    B-->>F: JSON Response
    F-->>U: 页面更新

    Note over B: 统一错误格式
    Note over B: Request ID 追踪
    Note over B: Rate Limit 限流
```

**统一响应格式**：

```json
// 成功响应
{
  "items": [...],
  "total": 100,
  "skip": 0,
  "limit": 50
}

// 错误响应
{
  "error": {
    "code": "TASK_NOT_FOUND",
    "message": "Task 123 not found",
    "details": {"task_id": 123}
  },
  "request_id": "abc12345"
}
```

---

## 4. 容器化最佳实践

### 4.1 Dockerfile 编写规范

#### 4.1.1 多阶段构建（推荐）

```dockerfile
# ========== 示例：Next.js 应用 ==========
# 构建阶段
FROM node:22-alpine AS builder
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci
COPY . .
RUN npm run build

# 生产阶段
FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production

# 安全：创建非 root 用户
RUN addgroup --system --gid 1001 nodejs
RUN adduser --system --uid 1001 nextjs

# 仅复制必要文件
COPY --from=builder /app/public ./public
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static

# 数据目录
RUN mkdir -p /app/data && chown nextjs:nodejs /app/data
USER nextjs

EXPOSE 3000
CMD ["node", "server.js"]
```

#### 4.1.2 单阶段构建（简单场景）

```dockerfile
# ========== 示例：Node.js Express 应用 ==========
FROM node:18-alpine

# 安装必要工具
RUN apk add --no-cache tzdata curl \
    && cp /usr/share/zoneinfo/Asia/Shanghai /etc/localtime \
    && apk del tzdata

WORKDIR /app
COPY package*.json ./
RUN npm ci --production
COPY server.js ./
COPY src/ ./src/

RUN mkdir -p /app/data

EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=10s --retries=3 \
    CMD curl -f http://localhost:3000/health || exit 1

CMD ["node", "server.js"]
```

### 4.2 镜像构建流程

```mermaid
flowchart TB
    A[本地开发] --> B[npm run build]
    B --> C[docker build]
    C --> D{镜像仓库}
    
    D --> E[本地仓库<br/>docker save]
    D --> F[私有仓库<br/>harbor.local]
    D --> G[公网仓库<br/>docker.io]
    
    E --> H[手动部署]
    F --> I[K8s 部署]
    G --> J[CI/CD 自动部署]
```

### 4.3 镜像大小优化技巧

| 技术 | 效果 | 示例 |
|---|---|---|
| **多阶段构建** | 减少 50-70% | 分离 builder 和 runner |
| **Alpine 基础镜像** | 减少 80% | `node:alpine` vs `node:latest` |
| **npm ci --production** | 减少 30% | 仅安装生产依赖 |
| **清理缓存** | 减少 10% | `rm -rf /var/cache/apk/*` |
| **压缩静态文件** | 减少 20% | Webpack/Gzip |

---

## 5. Kubernetes 部署模式

### 5.1 单文件部署模式（推荐入门）

将所有资源定义在一个 YAML 文件中：

```yaml
# ========== k8s/deploy.yaml - 完整部署配置 ==========

# 1. Namespace 隔离
apiVersion: v1
kind: Namespace
metadata:
  name: my-app
---
# 2. ConfigMap 配置
apiVersion: v1
kind: ConfigMap
metadata:
  name: my-app-config
  namespace: my-app
data:
  DB_PATH: "/app/data/app.db"
  LOG_LEVEL: "INFO"
  TZ: "Asia/Shanghai"
  # 代理配置（可选）
  # HTTP_PROXY: "http://proxy:8080"
---
# 3. Secret 密钥
apiVersion: v1
kind: Secret
metadata:
  name: my-app-secrets
  namespace: my-app
type: Opaque
stringData:
  API_TOKEN: "your-secret-token"
---
# 4. Deployment 部署
apiVersion: apps/v1
kind: Deployment
metadata:
  name: my-app
  namespace: my-app
  labels:
    app: my-app
    version: v1
spec:
  replicas: 1                    # SQLite 单副本
  strategy:
    type: Recreate               # 单副本必须用 Recreate
  selector:
    matchLabels:
      app: my-app
  template:
    metadata:
      labels:
        app: my-app
        version: v1
    spec:
      nodeSelector:
        kubernetes.io/arch: amd64
      containers:
      - name: my-app
        image: my-app:latest
        imagePullPolicy: IfNotPresent
        ports:
        - name: http
          containerPort: 3000
          protocol: TCP
        envFrom:
        - configMapRef:
            name: my-app-config
        - secretRef:
            name: my-app-secrets
        volumeMounts:
        - name: data
          mountPath: /app/data
        - name: tz-config
          mountPath: /etc/localtime
          readOnly: true
        resources:
          requests:
            memory: "256Mi"
            cpu: "250m"
          limits:
            memory: "1Gi"
            cpu: "1000m"
        livenessProbe:
          httpGet:
            path: /health
            port: 3000
          initialDelaySeconds: 30
          periodSeconds: 30
          timeoutSeconds: 10
          failureThreshold: 3
        readinessProbe:
          httpGet:
            path: /health
            port: 3000
          initialDelaySeconds: 10
          periodSeconds: 10
          timeoutSeconds: 5
          failureThreshold: 3
      volumes:
      - name: data
        hostPath:
          path: /mnt/data/my-app
          type: DirectoryOrCreate
      - name: tz-config
        hostPath:
          path: /usr/share/zoneinfo/Asia/Shanghai
          type: File
---
# 5. Service 服务
apiVersion: v1
kind: Service
metadata:
  name: my-app
  namespace: my-app
spec:
  type: ClusterIP
  ports:
  - port: 80
    targetPort: 3000
    protocol: TCP
    name: http
  selector:
    app: my-app
---
# 6. Ingress 入口
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: my-app-ingress
  namespace: my-app
  annotations:
    nginx.ingress.kubernetes.io/proxy-read-timeout: "3600"
    nginx.ingress.kubernetes.io/proxy-send-timeout: "3600"
spec:
  ingressClassName: nginx
  rules:
  - host: my-app.local
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: my-app
            port:
              number: 80
```

### 5.2 部署模式对比

```mermaid
flowchart TB
    subgraph 单文件模式
        A1[一个 YAML 文件]
        A2[所有资源定义]
        A3[一键部署/删除]
    end

    subgraph 分离文件模式
        B1[namespace.yaml]
        B2[configmap.yaml]
        B3[deployment.yaml]
        B4[service.yaml]
        B5[ingress.yaml]
    end

    subgraph Helm模式
        C1[Chart 模板]
        C2[values.yaml]
        C3[模板渲染]
    end

    A1 --> A2 --> A3
    B1 --> B2 --> B3 --> B4 --> B5
    C1 --> C2 --> C3

    A3 -.->|简单项目| D[推荐]
    B5 -.->|中等项目| E[可选]
    C3 -.->|复杂项目| F[进阶]
```

### 5.3 部署命令速查

```bash
# ========== 部署操作 ==========

# 一键部署
kubectl apply -f k8s/deploy.yaml

# 查看部署状态
kubectl get all -n my-app

# 查看 Pod 详情
kubectl describe pod -l app=my-app -n my-app

# 查看日志
kubectl logs -f deployment/my-app -n my-app

# 进入容器
kubectl exec -it deployment/my-app -n my-app -- sh

# 查看数据文件
kubectl exec deployment/my-app -n my-app -- cat /app/data/app.db

# 重启部署
kubectl rollout restart deployment/my-app -n my-app

# 删除部署
kubectl delete -f k8s/deploy.yaml
```

---

## 6. 配置管理与安全

### 6.1 配置分层设计

```mermaid
flowchart TB
    subgraph 配置层级
        A[镜像内置<br/>默认配置]
        B[ConfigMap<br/>环境配置]
        C[Secret<br/>敏感配置]
        D[命令行参数<br/>动态配置]
    end

    subgraph 优先级
        E[D 覆盖 C]
        F[C 覆盖 B]
        G[B 覆盖 A]
    end

    A --> G --> F --> E
```

**配置分类原则**：

| 配置类型 | 存储位置 | 示例 |
|---|---|---|
| **默认值** | 代码/镜像 | `LOG_LEVEL = "INFO"` |
| **环境差异** | ConfigMap | `DB_PATH`, `TZ` |
| **敏感信息** | Secret | `API_TOKEN`, `PASSWORD` |
| **动态参数** | 命令行 | `--port=3000` |

### 6.2 ConfigMap 最佳实践

```yaml
# ========== ConfigMap 配置示例 ==========

apiVersion: v1
kind: ConfigMap
metadata:
  name: app-config
  namespace: my-app
data:
  # 基础配置
  NODE_ENV: "production"
  TZ: "Asia/Shanghai"
  
  # 数据库配置
  DB_PATH: "/app/data/app.db"
  
  # 日志配置
  LOG_LEVEL: "INFO"
  
  # 功能配置
  SYNC_DAYS: "30"
  
  # 代理配置（注释状态）
  # HTTP_PROXY: "http://proxy:8080"
  # HTTPS_PROXY: "http://proxy:8080"
  # NO_PROXY: "localhost,127.0.0.1,10.*"
---
# 在 Deployment 中引用
spec:
  containers:
  - name: app
    envFrom:
    - configMapRef:
        name: app-config
```

### 6.3 Secret 安全实践

```yaml
# ========== Secret 配置示例 ==========

apiVersion: v1
kind: Secret
metadata:
  name: app-secrets
  namespace: my-app
type: Opaque
stringData:
  # API 认证
  API_TOKEN: "your-api-token"
  
  # 数据库密码
  DB_PASSWORD: "your-db-password"
  
  # GitHub Token（示例）
  GITHUB_TOKEN: "ghp_xxxx"
  
  # 认证文件（JSON 格式）
  auth.json: |
    {
      "auths": {
        "docker.io": {
          "auth": "base64(username:password)"
        }
      }
    }
---
# 挂载为文件（推荐）
spec:
  volumes:
  - name: auth
    secret:
      secretName: app-secrets
      items:
      - key: auth.json
        path: auth.json
  containers:
  - name: app
    volumeMounts:
    - name: auth
      mountPath: /etc/app
      readOnly: true      # 只读挂载
```

**安全建议**：

```mermaid
flowchart LR
    subgraph 安全措施
        A[不提交 Secret 到 Git]
        B[使用 RBAC 限制访问]
        C[定期轮换密钥]
        D[加密存储]
    end

    subgraph 实现方式
        E[使用 .gitignore]
        F[Kubernetes RBAC]
        G[CronJob 自动更新]
        H[Sealed Secrets]
    end

    A --> E
    B --> F
    C --> G
    D --> H
```

---

## 7. 数据持久化策略

### 7.1 持久化方案对比

```mermaid
flowchart TB
    subgraph 轻量方案
        A[hostPath]
        B[emptyDir]
    end

    subgraph 标准方案
        C[PVC + StorageClass]
        D[NFS]
    end

    subgraph 特点
        E[简单<br/>单节点]
        F[临时<br/>Pod 内]
        G[标准<br/>多节点]
        H[共享<br/>多节点]
    end

    A --> E
    B --> F
    C --> G
    D --> H
```

### 7.2 hostPath 实践（小团队推荐）

```yaml
# ========== hostPath 持久化 ==========

spec:
  volumes:
  - name: data
    hostPath:
      path: /mnt/data/my-app    # 宿主机路径
      type: DirectoryOrCreate   # 自动创建目录
  
  containers:
  - name: app
    volumeMounts:
    - name: data
      mountPath: /app/data      # 容器内路径
```

**hostPath 注意事项**：

| 项目 | 说明 |
|---|---|
| **适用场景** | 单节点集群、开发测试环境 |
| **数据位置** | 固定在特定节点 |
| **节点故障** | 数据无法自动迁移 |
| **备份策略** | 需要手动备份宿主机目录 |

### 7.3 PVC 持久化（生产推荐）

```yaml
# ========== PVC 持久化 ==========

apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: app-data
  namespace: my-app
spec:
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 1Gi
  storageClassName: local-path    # 根据集群配置
---
# 在 Deployment 中使用
spec:
  volumes:
  - name: data
    persistentVolumeClaim:
      claimName: app-data
```

### 7.4 数据备份策略

```mermaid
flowchart LR
    subgraph 备份方法
        A[手动导出]
        B[CronJob 定时备份]
        C[Velero 全量备份]
    end

    subgraph 备份内容
        D[SQLite 数据库]
        E[JSON 配置文件]
        F[日志文件]
    end

    A --> D
    B --> D --> E
    C --> D --> E --> F
```

**备份 CronJob 示例**：

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: app-backup
  namespace: my-app
spec:
  schedule: "0 2 * * *"     # 每天凌晨 2 点
  jobTemplate:
    spec:
      template:
        spec:
          containers:
          - name: backup
            image: alpine:3.18
            command:
            - /bin/sh
            - -c
            - |
              cp /app/data/app.db /app/data/backup/app.db.$(date +%Y%m%d)
            volumeMounts:
            - name: data
              mountPath: /app/data
          volumes:
          - name: data
            hostPath:
              path: /mnt/data/my-app
          restartPolicy: OnFailure
```

---

## 8. 定时任务处理

### 8.1 CronJob 调度模式

```mermaid
sequenceDiagram
    participant K as Kubernetes
    participant C as CronJob
    participant J as Job
    participant P as Pod
    participant A as App API

    K->>C: Cron 时间到达
    C->>J: 创建 Job
    J->>P: 创建 Pod
    P->>A: HTTP POST /api/sync
    A-->>P: 响应结果
    P-->>J: 完成状态
    J-->>C: 记录历史

    Note over C: concurrencyPolicy: Forbid
    Note over C: successfulJobsHistoryLimit: 3
```

### 8.2 CronJob 实战示例

```yaml
# ========== 定时同步任务 ==========

apiVersion: batch/v1
kind: CronJob
metadata:
  name: app-sync
  namespace: my-app
spec:
  schedule: "0 6 * * *"           # 每天 6:00
  concurrencyPolicy: Forbid       # 禁止并发执行
  successfulJobsHistoryLimit: 3   # 保留 3 个成功记录
  failedJobsHistoryLimit: 1       # 保留 1 个失败记录
  jobTemplate:
    spec:
      template:
        spec:
          containers:
          - name: sync
            image: curlimages/curl:8.12.1
            command:
            - /bin/sh
            - -c
            - |
              curl -X POST http://my-app/api/sync \
                -H "Content-Type: application/json" \
                -d '{"days": 30}' \
                -s \
                -f \
                --connect-timeout 30 \
                --max-time 3600
          restartPolicy: OnFailure
```

### 8.3 定时任务设计要点

| 配置项 | 推荐值 | 说明 |
|---|---|---|
| `schedule` | 根据业务 | 避开高峰时段 |
| `concurrencyPolicy` | `Forbid` | 防止任务堆积 |
| `successfulJobsHistoryLimit` | `3` | 减少资源占用 |
| `failedJobsHistoryLimit` | `1` | 保留失败记录排查 |
| `restartPolicy` | `OnFailure` | 失败时重试 |

---

## 9. 健康检查与可观测性

### 9.1 健康检查配置

```mermaid
flowchart TB
    subgraph 探针类型
        A[livenessProbe<br/>存活检查]
        B[readinessProbe<br/>就绪检查]
        C[startupProbe<br/>启动检查]
    end

    subgraph 检查内容
        D[HTTP 端点]
        E[TCP 端口]
        F[命令执行]
    end

    A --> D --> E --> F
    B --> D --> E --> F
    C --> D --> E --> F
```

**探针配置示例**：

```yaml
# ========== 健康检查配置 ==========

containers:
- name: app
  # 存活探针 - 检查服务是否存活
  livenessProbe:
    httpGet:
      path: /health
      port: 3000
    initialDelaySeconds: 30   # 启动后等待 30 秒
    periodSeconds: 30         # 每 30 秒检查一次
    timeoutSeconds: 10        # 超时时间
    failureThreshold: 3       # 连续 3 次失败重启

  # 就绪探针 - 检查服务是否可接收请求
  readinessProbe:
    httpGet:
      path: /health
      port: 3000
    initialDelaySeconds: 10
    periodSeconds: 10
    timeoutSeconds: 5
    failureThreshold: 3
```

### 9.2 健康端点设计

```python
# ========== FastAPI 健康检查示例 ==========

@app.get("/api/health")
async def health_check():
    """Liveness probe - 简单存活检查"""
    return {"status": "ok", "version": settings.APP_VERSION}


@app.get("/api/ready")
async def readiness_check():
    """Readiness probe - 深度就绪检查"""
    checks = {}
    
    # 检查数据库
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = {"status": "ok"}
    except Exception as exc:
        checks["database"] = {"status": "failed", "error": str(exc)}
    
    # 检查关键服务
    try:
        from app.scheduler import scheduler
        checks["scheduler"] = {"status": "ok" if scheduler.running else "stopped"}
    except Exception as exc:
        checks["scheduler"] = {"status": "failed", "error": str(exc)}
    
    # 综合判断
    all_ok = all(c.get("status") in ("ok", "running") for c in checks.values())
    status_code = 200 if all_ok else 503
    
    return JSONResponse(
        status_code=status_code,
        content={"status": "ok" if all_ok else "degraded", "checks": checks}
    )
```

### 9.3 日志与监控

```mermaid
flowchart TB
    subgraph 日志输出
        A[stdout/stderr]
        B[JSON 结构化]
        C[日志级别]
    end

    subgraph 日志收集
        D[kubectl logs]
        E[Elasticsearch]
        F[Loki]
    end

    subgraph 监控指标
        G[Prometheus]
        H[Grafana]
        I[自定义指标]
    end

    A --> D --> E --> F
    B --> C --> G --> H --> I
```

**日志最佳实践**：

| 实践 | 说明 |
|---|---|
| **输出 stdout** | 容器日志不写入文件 |
| **JSON 格式** | 便于日志系统解析 |
| **包含 Request ID** | 便于追踪问题 |
| **区分级别** | DEBUG/INFO/WARNING/ERROR |
| **不暴露敏感信息** | 密码/token 不打印 |

---

## 10. 开发运维一体化流程

### 10.1 开发到部署流程

```mermaid
flowchart TB
    subgraph 开发阶段
        A[本地开发]
        B[编写代码]
        C[单元测试]
        D[本地验证]
    end

    subgraph 构建阶段
        E[构建镜像]
        F[镜像测试]
        G[推送仓库]
    end

    subgraph 部署阶段
        H[更新 YAML]
        I[kubectl apply]
        J[验证部署]
    end

    subgraph 监控阶段
        K[健康检查]
        L[日志监控]
        M[告警处理]
    end

    A --> B --> C --> D
    D --> E --> F --> G
    G --> H --> I --> J
    J --> K --> L --> M
```

### 10.2 快速迭代脚本

```bash
# ========== build-and-deploy.sh ==========

#!/bin/bash
set -e

APP_NAME="my-app"
NAMESPACE="my-app"
IMAGE_TAG="${1:-latest}"

echo "=== 构建 ${APP_NAME} 镜像 ==="
docker build -t ${APP_NAME}:${IMAGE_TAG} .

echo "=== 推送镜像到仓库 ==="
# 本地部署无需推送，直接使用本地镜像
# docker push ${APP_NAME}:${IMAGE_TAG}

echo "=== 部署到 Kubernetes ==="
kubectl apply -f k8s/deploy.yaml

echo "=== 等待部署完成 ==="
kubectl rollout status deployment/${APP_NAME} -n ${NAMESPACE} --timeout=60s

echo "=== 验证部署 ==="
kubectl get pods -n ${NAMESPACE}
kubectl logs deployment/${APP_NAME} -n ${NAMESPACE} --tail=20

echo "=== 部署完成！ ==="
echo "访问地址: http://my-app.local"
```

### 10.3 版本管理策略

```mermaid
flowchart LR
    subgraph 镜像版本
        A[latest<br/>开发版本]
        B[v1.0.0<br/>稳定版本]
        C[v1.0.0-20260420<br/>日期版本]
    end

    subgraph 部署策略
        D[开发环境<br/>latest]
        E[测试环境<br/>v1.0.x]
        F[生产环境<br/>v1.0.0]
    end

    A --> D
    B --> E --> F
    C --> F
```

---

## 11. 常见问题与解决方案

### 11.1 问题诊断流程

```mermaid
flowchart TB
    A[Pod 异常] --> B{Pod 状态}
    
    B -- Pending --> C[检查资源/调度]
    B -- Running --> D[检查日志/健康]
    B -- Failed --> E[检查退出原因]
    B -- CrashLoopBackOff --> F[检查启动日志]
    
    C --> G[kubectl describe pod]
    D --> H[kubectl logs]
    E --> I[kubectl describe pod]
    F --> J[kubectl logs --previous]
    
    G --> K[解决资源不足]
    H --> L[修复应用错误]
    I --> M[检查配置/权限]
    J --> N[修复启动脚本]
```

### 11.2 常见问题速查表

| 问题现象 | 可能原因 | 解决方案 |
|---|---|---|
| Pod 一直 Pending | 资源不足/节点选择问题 | 检查 `kubectl describe pod` |
| Pod 启动后立即退出 | 启动命令错误/配置问题 | 查看 `kubectl logs --previous` |
| CrashLoopBackOff | 应用反复崩溃 | 检查健康探针配置 |
| 健康检查失败 | 服务未启动/端口错误 | 调整 `initialDelaySeconds` |
| 数据丢失 | 未配置持久化 | 添加 hostPath/PVC |
| 时区不正确 | 未设置 TZ | ConfigMap 配置 TZ |
| 代理无效 | 未传递环境变量 | 添加 HTTP_PROXY 到 ConfigMap |
| 镜像拉取失败 | 镜像不存在/仓库问题 | 检查镜像名称和仓库地址 |
| Ingress 不通 | 域名/DNS 问题 | 检查 Ingress 配置和域名解析 |

### 11.3 排错命令速查

```bash
# ========== Pod 问题排查 ==========

# 查看 Pod 状态
kubectl get pods -n my-app -o wide

# 查看 Pod 详情
kubectl describe pod <pod-name> -n my-app

# 查看当前日志
kubectl logs <pod-name> -n my-app

# 查看上次失败日志
kubectl logs <pod-name> -n my-app --previous

# 进入容器调试
kubectl exec -it <pod-name> -n my-app -- sh

# 查看容器资源使用
kubectl top pod <pod-name> -n my-app

# ========== 网络问题排查 ==========

# 测试 Service 连通性
kubectl run test --image=alpine --rm -it -- wget -qO- http://my-app:80

# 查看 Ingress 配置
kubectl get ingress -n my-app
kubectl describe ingress <ingress-name> -n my-app

# ========== 配置问题排查 ==========

# 查看 ConfigMap
kubectl get configmap -n my-app
kubectl describe configmap <config-name> -n my-app

# 查看 Secret
kubectl get secret -n my-app
kubectl describe secret <secret-name> -n my-app

# 导出 Secret 内容（base64 解码）
kubectl get secret <secret-name> -n my-app -o jsonpath='{.data.API_TOKEN}' | base64 -d
```

---

## 12. 附录：部署模板速查

### 12.1 最小化部署模板

```yaml
# ========== 最小化部署模板 ==========

apiVersion: apps/v1
kind: Deployment
metadata:
  name: simple-app
spec:
  replicas: 1
  selector:
    matchLabels:
      app: simple-app
  template:
    metadata:
      labels:
        app: simple-app
    spec:
      containers:
      - name: app
        image: simple-app:latest
        ports:
        - containerPort: 3000
---
apiVersion: v1
kind: Service
metadata:
  name: simple-app
spec:
  ports:
  - port: 80
    targetPort: 3000
  selector:
    app: simple-app
```

### 12.2 完整部署模板（推荐）

```yaml
# ========== 完整部署模板（含所有最佳实践） ==========

apiVersion: v1
kind: Namespace
metadata:
  name: my-app
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: my-app-config
  namespace: my-app
data:
  TZ: "Asia/Shanghai"
  LOG_LEVEL: "INFO"
  NODE_ENV: "production"
---
apiVersion: v1
kind: Secret
metadata:
  name: my-app-secrets
  namespace: my-app
type: Opaque
stringData:
  API_TOKEN: "your-token"
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: my-app
  namespace: my-app
  labels:
    app: my-app
    version: v1
spec:
  replicas: 1
  strategy:
    type: Recreate
  selector:
    matchLabels:
      app: my-app
  template:
    metadata:
      labels:
        app: my-app
        version: v1
    spec:
      containers:
      - name: my-app
        image: my-app:latest
        imagePullPolicy: IfNotPresent
        ports:
        - name: http
          containerPort: 3000
        envFrom:
        - configMapRef:
            name: my-app-config
        - secretRef:
            name: my-app-secrets
        volumeMounts:
        - name: data
          mountPath: /app/data
        - name: tz-config
          mountPath: /etc/localtime
          readOnly: true
        resources:
          requests:
            memory: "256Mi"
            cpu: "250m"
          limits:
            memory: "1Gi"
            cpu: "1000m"
        livenessProbe:
          httpGet:
            path: /health
            port: 3000
          initialDelaySeconds: 30
          periodSeconds: 30
        readinessProbe:
          httpGet:
            path: /health
            port: 3000
          initialDelaySeconds: 10
          periodSeconds: 10
      volumes:
      - name: data
        hostPath:
          path: /mnt/data/my-app
          type: DirectoryOrCreate
      - name: tz-config
        hostPath:
          path: /usr/share/zoneinfo/Asia/Shanghai
          type: File
---
apiVersion: v1
kind: Service
metadata:
  name: my-app
  namespace: my-app
spec:
  type: ClusterIP
  ports:
  - port: 80
    targetPort: 3000
  selector:
    app: my-app
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: my-app-ingress
  namespace: my-app
spec:
  ingressClassName: nginx
  rules:
  - host: my-app.local
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: my-app
            port:
              number: 80
```

### 12.3 CronJob 模板

```yaml
# ========== CronJob 定时任务模板 ==========

apiVersion: batch/v1
kind: CronJob
metadata:
  name: my-app-sync
  namespace: my-app
spec:
  schedule: "0 6 * * *"
  concurrencyPolicy: Forbid
  successfulJobsHistoryLimit: 3
  failedJobsHistoryLimit: 1
  jobTemplate:
    spec:
      template:
        spec:
          containers:
          - name: sync
            image: curlimages/curl:latest
            command:
            - curl
            - -X POST
            - http://my-app/api/sync
            - -H
            - "Content-Type: application/json"
            - -d
            - '{"action": "sync"}'
            - -s
            - -f
          restartPolicy: OnFailure
```

---

## 总结

本文基于 4 个实际项目的部署经验，总结了小团队在 Kubernetes 上开发和部署 Web 应用的最佳实践：

### 核心要点

1. **All-in-One 架构** - 简化部署复杂度
2. **SQLite/JSON 存储** - 减少运维负担
3. **单文件部署** - 降低配置管理成本
4. **ConfigMap + Secret** - 配置与安全分离
5. **hostPath 持久化** - 简单可靠的数据存储
6. **健康检查** - 确保服务稳定性
7. **自动化脚本** - 加快迭代速度

### 渐进式演进路径

```mermaid
flowchart LR
    A[All-in-One<br/>SQLite] --> B[分离前后端<br/>SQLite]
    B --> C[分离前后端<br/>PostgreSQL]
    C --> D[微服务架构<br/>分布式存储]
    
    E[单副本<br/>hostPath] --> F[单副本<br/>PVC]
    F --> G[多副本<br/>PVC]
    
    H[手动部署] --> I[脚本部署]
    I --> J[CI/CD 自动部署]
    
    A --> E --> H
    B --> F --> I
    C --> G --> J
```

小团队应根据业务发展阶段，选择合适的架构复杂度，避免过度设计。

---

**文档结束**