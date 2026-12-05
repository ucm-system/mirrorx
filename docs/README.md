# MirrorX 文档导航

本目录区分**当前系统说明**与**历史需求基线**。接口字段以运行实例的 OpenAPI 为准，自动化操作流程以 `llms-full.txt` 为唯一完整正文，避免维护多份相互漂移的 Agent 指南。

## 当前文档

| 文档 | 用途 |
|---|---|
| [`DESIGN.md`](DESIGN.md) | 当前系统设计：技术选型、三类任务、队列与调度、数据模型、API、安全和部署 |
| [`RELIABILITY.md`](RELIABILITY.md) | 可靠性设计：超时边界、重试、慢链接、代理与网络调优 |
| [`WSL_DOCKER_FIX.md`](WSL_DOCKER_FIX.md) | Windows/WSL 下运行 skopeo 与 Docker 的排障说明 |
| [`K8S-TEAM-PRACTICE.md`](K8S-TEAM-PRACTICE.md) | Kubernetes 团队实践与部署参考 |

## API 与 Agent

- 运行实例的 `GET /api` 返回服务发现信息及文档链接。
- OpenAPI：`/openapi.json`；Swagger UI：`/docs`；ReDoc：`/redoc`。这些路径位于服务根路径，不在 `/api` 下。
- Web 部署中的 `/llms.txt` 是短导航；`/llms-full.txt` 是 Agent 与自动化调用方的**唯一完整操作指南**。源文件分别位于 [`frontend/public/llms.txt`](../frontend/public/llms.txt) 和 [`frontend/public/llms-full.txt`](../frontend/public/llms-full.txt)。
- 可直接参考的 curl 请求见 [`examples/curl-examples.sh`](../examples/curl-examples.sh)。

直接启动本地后端时，通常以 `http://localhost:8000` 作为服务源；All-in-one 部署则使用实际 Web 服务源。Vite 开发服务器只代理 `/api`，交互式后端文档请访问后端端口。

## 历史资料

[`requirements.md`](requirements.md) 是项目早期需求与环境假设的历史基线，**不是当前实现规范**。其中关于 React 版本、样式方案、代理传递、Cron 描述和即时执行等描述可能只反映当时设计；当前行为请查阅本导航中的设计文档、OpenAPI 与完整 Agent 指南。

## 运维边界

- 管理 API（含 Agent API）当前没有用户认证，公网或共享环境必须由可信网关和网络策略保护。
- Registry 凭据仅用于出站 skopeo 访问，不等于管理 API 认证。
- SQLite 与进程内队列要求单副本；Kubernetes 使用 `replicas: 1` 和 `Recreate`，不要水平扩容。
- 创建或入队成功不代表镜像同步完成；调用方必须轮询终态并读取日志。仓库父任务成功后，还需检查其子任务。
