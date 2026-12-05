# MirrorX 需求文档（历史基线）

> **文档状态：历史需求记录，不是当前实现规范。**
>
> 本文保留项目早期的业务目标、内部网络地址和部署假设，用于追溯需求来源。文中的 React 18/纯 CSS、代理只走环境变量、Cron 说明由前端静态展示、单次任务立即执行、Linux 根目录启动脚本等描述均可能已被后续实现替代，不应作为开发或自动化调用依据。
>
> 当前架构见 [`DESIGN.md`](DESIGN.md)，文档入口见 [`README.md`](README.md)，接口字段以运行实例的 `/openapi.json` 为准，完整 Agent 操作语义以 `/llms-full.txt`（源文件 [`../frontend/public/llms-full.txt`](../frontend/public/llms-full.txt)）为准。

## 项目概述

MirrorX 是一个容器镜像同步系统，用于将公网镜像（如 docker.io）定时/手动同步到私有镜像仓库。基于 skopeo 实现无守护进程同步，提供 Web 管理界面、Cron 定时调度、实时日志流和失败通知。

---

## 部署环境

| 项目 | 配置 |
|------|------|
| 目标私有仓库 | `registry.example.com/your-project/` |
| 源镜像 | 公网仓库（如 `docker.io`、`docker.1ms.run` 等） |
| 网络 | 源站需通过代理访问，目标仓库直连 |
| 代理地址 | `http://proxyjp.huawei.com:8080` |
| NO_PROXY | `registry.example.com,localhost,127.0.0.1,10.*,100.*,172.*` |
| 时区 | Asia/Shanghai（东八区） |
| 架构 | x86_64 (amd64) + arm64 (aarch64) |

---

## 核心功能

### 1. 镜像同步

- 使用 `skopeo copy --all` 同步多架构镜像（amd64 + arm64）
- 支持源/目标仓库 TLS 验证开关
- 支持认证文件方式登录镜像仓（`skopeo login --authfile`）
- 代理由系统环境变量 `HTTP_PROXY`/`HTTPS_PROXY` 控制，代码不干预

### 2. 任务管理

| 操作 | 说明 |
|------|------|
| 创建任务 | 填写源镜像、目标镜像、Cron 表达式 |
| 定时任务 | 按 Cron 表达式定期同步，可创建后暂停 |
| 一次性任务 | 立即执行一次 |
| 手动触发 | 点击"运行"立即执行 |
| 批量运行 | 一键触发所有活跃任务 |
| 暂停/恢复 | 暂停定时调度，不删除任务 |
| 删除任务 | 删除任务及关联日志 |

### 3. 调度

- 5 位 Cron 表达式：`分 时 日 月 周`
- 时区固定为 Asia/Shanghai（东八区）
- Cron 说明为前端静态展示（不请求后端接口）

### 4. 日志与监控

- 实时日志流：SSE 推送 skopeo 输出到前端终端样式面板
- 终端样式：黑色背景 + 等宽字体 + 闪烁光标 + 自动滚动
- 历史日志：按时间倒序展示，带复制按钮
- 同步失败时发送 Webhook 通知（可选）

### 5. Web 界面

- 统计卡片（总数、活跃、成功、失败）
- 任务列表（支持搜索、状态过滤、类型过滤、分页）
- 暗色模式（`prefers-color-scheme` + 手动切换）
- 骨架屏加载状态
- SSE 实时终端面板（仿 GitHub Terminal 风格）

---

## 技术架构

```
Browser → nginx(:80) → static React SPA
                    → proxy /api → uvicorn(:8000) → FastAPI
                                                      ↓
                                            SQLite ← APScheduler → skopeo (subprocess)
                                            (sync.db)   (cron)      (image transfer)
```

| 层级 | 技术栈 |
|------|--------|
| 后端 | Python 3.11+ / FastAPI / SQLAlchemy (SQLite) / APScheduler |
| 前端 | React 18 / Vite / 纯 CSS（无框架） |
| 同步 | skopeo (子进程调用，支持重试 + 流式输出) |
| 代理 | 系统环境变量（`HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY`），代码不修改 |
| 部署 | Docker all-in-one / K8s 单副本 / Linux 脚本 |

---

## 部署方式

### 开发模式
```bash
# Linux
./start.sh   # 启动
./stop.sh    # 停止

# Windows
start.bat
stop.bat
```

### Docker
```bash
docker compose up -d
```

### K8s
```bash
kubectl apply -f k8s/allinone-deployment.yaml
```

---

## 已知约束

1. **单副本**：SQLite 单节点，K8s 部署 `replicas: 1`，`Recreate` 策略
2. **skopeo 版本**：不支持 `--src-proxy`/`--dest-proxy`、`--preserve-digests` 等较新参数
3. **架构过滤**：skopeo 不支持选择性复制架构，`--all` 会复制全部架构
4. **skopeo 需安装**：必须在系统 PATH 或设置 `SKOPEO_PATH` 环境变量
5. **代理配置**：在 K8s ConfigMap 或系统环境变量中设置，不在代码中硬编码
