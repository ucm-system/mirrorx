# MirrorX 可靠性加固记录

## 故障现象

用户报告：当源/目标 registry 链接较慢时，服务整体卡死（所有 HTTP 请求无响应），
随后被自动重启。

重启机制：K8s liveness 探针请求 `/health`（period 30s、timeout 10s、
failureThreshold 3）。事件循环被阻塞超过约 40s 后探针连续失败 3 次，容器被重启。

## 故障链复盘

```
慢 registry 链接
  → SSE 客户端消费慢，ASGI send() 背压
  → controller.py 的 event_stream() 挂起在 yield 点
  → 但 yield 位于 `with _stream_lock:` 块内，锁一直被持有
  → execution._output_cb（事件循环内，sync_engine on_output 回调）
    需要 `with _stream_lock:` → 事件循环被锁死
  → 所有请求（包括 /health）无响应
  → liveness 连续失败 → 容器重启
```

次要放大因素：

1. **sync_engine.py 超时语义错误**：`SYNC_TIMEOUT` 被用于
   `asyncio.wait_for(proc.stdout.readline(), timeout=…)`，即**每一行**输出
   的超时，而不是单次 attempt 的整体超时。慢链接下传输一个大 layer 时长时间
   无输出，永远触发不了该超时；进程实际是被外部（或永不）终止。更糟的是：
   一旦真的超时/失败，应用层还会重试 3 次（每次 30-60s backoff），单个任务
   可以霸占并发槽 3 小时以上，队列堆积 —— 用户观感就是"服务卡死"。
2. **能力探测阻塞事件循环**：`_check_skopeo_builtin_retry_support()` 每次同步
   开始都在事件循环里执行阻塞的 `subprocess.run(timeout=5)`，最坏情况整体
   卡顿 5 秒。
3. **SQLite 默认配置**：默认 journal 模式（DELETE）下读写互相阻塞，读写
   并发时容易 `database is locked`；busy timeout 默认为 0，瞬间报错。
4. **缺少可观测性**：没有手段确认"是谁阻塞了事件循环"。
5. **代理链路缓冲**：nginx 默认开启 proxy_buffering，SSE 流会被缓冲，
   慢客户端的背压直接作用到 uvicorn。

## 修复内容

| # | 文件 | 修复 |
|---|---|---|
| 1 | `backend/app/features/tasks/controller.py` | SSE 生成器锁内只做快照（拷贝新行、判断 buffer 存在性）；JSON 序列化、`yield`、DB 轮询全部移到锁外。**绝不持有锁跨越 yield/await**。`StreamingResponse` 增加 `X-Accel-Buffering: no`、`Cache-Control: no-cache` 响应头 |
| 2 | `backend/app/sync_engine.py` | `SYNC_TIMEOUT` 改为**单次 attempt 总超时**（`asyncio.wait_for` 包住"读输出 + `proc.wait()`"）；新增 `SYNC_INACTIVITY_TIMEOUT`（默认 0=禁用）作为可选的逐行不活动超时；能力探测结果模块级缓存并用 `asyncio.to_thread` 执行；子进程 POSIX 下以 `start_new_session=True` 启动，超时/取消时 `killpg` 杀整个进程组（Windows 用 `proc.kill()`）；超时错误信息区分 "total attempt timeout" 与 "inactivity timeout" |
| 3 | `backend/app/main.py` | lifespan 内启动事件循环看门狗：每 1s 测一次 loop lag（`loop.time()` 差值），lag > 2s 记录 warning（带秒数）；关闭时取消 |
| 4 | `backend/app/database.py` | `connect_args` 增加 `"timeout": 30`（busy timeout）；连接事件执行 `PRAGMA journal_mode=WAL`、`PRAGMA synchronous=NORMAL`（内存库自动跳过 WAL） |
| 5 | `docker/nginx.conf` | `/api/` location 增加 `proxy_buffering off;`，SSE 不再被缓冲 |
| 6 | `k8s/allinone-deployment.yaml`、`docker-compose.yml` | 增加新环境变量 `SYNC_INACTIVITY_TIMEOUT`（默认 0，带注释） |

## 根因如何被消除

- **锁死事件循环（主凶）**：`_stream_lock` 的临界区现在只包含内存快照操作
  （微秒级）。`execution._output_cb` 与 SSE 生成器在锁上最多互相等待几微秒，
  慢客户端的背压只会让该 SSE 连接自己的 `yield` 挂起，不再持有任何锁，
  事件循环与 `/health` 始终可用。
- **单任务霸占并发槽**：`SYNC_TIMEOUT` 现在约束的是单次 attempt 的整体耗时，
  慢链接再也无法无限拖住一个槽位；应用层重试的总耗时上限变得可预测
  （3 次 × SYNC_TIMEOUT + backoff）。
- **逐行超时误伤**：`SYNC_INACTIVITY_TIMEOUT` 默认禁用（0）—— 慢链接合法的
  长静默期不会被杀；需要时运维可显式开启。
- **阻塞探测**：`skopeo --help` 探测最多执行一次（结果缓存），且在工作线程
  执行，事件循环不再被阻塞。
- **可观测性**：看门狗让"谁阻塞了循环"在日志里直接可见（带 lag 秒数），
  后续同类回归可在 liveness 重启前被发现。
- **代理缓冲**：`X-Accel-Buffering: no` + `proxy_buffering off` 保证 SSE
  事件即时到达客户端。

## 新增配置

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `SYNC_TIMEOUT` | `3600` | 单次 attempt 总超时（读输出 + 等待进程退出），秒 |
| `SYNC_INACTIVITY_TIMEOUT` | `0` | 逐行不活动超时，秒；`0` = 禁用（默认）。慢链接传输大 layer 时长时间无输出是合法的，因此默认不开启 |
| `SKOPEO_DEBUG` | `0` | 传递 skopeo 全局 `--debug`（copy 与 list-tags）。开启后每请求 HTTP 轨迹、重试决策、层细节会进入容器日志和 SyncLog 输出——排障时临时开启，平时关闭 |
| `SYNC_PREFLIGHT` | `1` | 正式传输前先跑 `skopeo copy --dry-run`（1.13+）秒级验证源/目的认证与推送权限；鉴权问题在几秒内报错，避免慢链接传完 25 分钟才在 push 阶段失败。超时（见下）则跳过预检继续 |
| `SYNC_PREFLIGHT_TIMEOUT` | `120` | 预检预算（秒）；超时视为预检不可用，继续正常同步 |

## 慢链接传输失败分析（2026-10-28 生产案例）

现象：quay.io → 目标仓库同步，大 blob（0.5–1.4GB）下载 25–50 分钟（期间 skopeo 断点续传正常工作），最后在 `uploading layer chunked: unauthorized` 失败；应用层重试又从头下载，循环数小时。

根因与对策：
- **失败点是目标仓库推送鉴权**，不是下载。最常见原因：推送 Bearer token 有效期短于慢链接传输时长；其次为凭据/项目权限未配对。
- **预检兜底（已实现）**：`--dry-run` 先做清单协商与鉴权握手，权限/凭据问题秒级失败，且报错附带中文处置指引（检查 REGISTRY_AUTH_FILE 凭据与项目权限、用小镜像验证）。
- **立即自检方法**：换一个几 MB 的小镜像推同一目标仓库——秒级成功说明权限没问题（是 token 有效期问题）；同样 401 说明就是凭据/权限问题，先修 authfile。
- 下载阶段的 `unexpected EOF → reconnecting after N bytes` 是 skopeo 断点续传正常工作，无需处理。

### 网络路径调优（多网卡 / 指定出口）

当 registry 流量走了次优链路（多网卡、ingress、代理）时，三种按优先级排序的调整方式：

1. **按 registry 指定代理（推荐，代码已支持）**：`SKOPEO_SRC_PROXY` / `SKOPEO_DEST_PROXY`（默认空）会让 skopeo copy 带上原生 `--src-proxy` / `--dest-proxy`，源/目的各走各的出口代理——比固定 IP 稳，因为不用跟踪 CDN 轮换。skopeo 1.14+。
2. **域名固定 IP（k8s `hostAliases` / compose `extra_hosts` / `docker run --add-host`）**：把 `quay.io`、`cdn.quay.io`、`registry.example.com` 写进 pod 的 /etc/hosts。⚠️ 目标走 CDN 时 IP 会轮换，只对自建 ingress/NAT/内网镜像入口这类稳定 IP 使用；同域名的所有相关主机名（含 CDN 域名）要一起指。
3. **集群网络层**：给 Pod 打 nodeName/节点亲和，调度到有优质出口的节点；或用 NetworkPolicy+自建 NAT 网关统一出口。

示例配置已在 `k8s/allinone-deployment.yaml`（hostAliases 与 SKOPEO_*_PROXY 注释块）与 `docker-compose.yml`（extra_hosts）中。

## Skopeo 版本与调试

- **版本策略**：Dockerfile 以 `quay.io/skopeo/stable:latest` 为基础镜像，构建时取该 tag 当时的稳定版（跟随上游，当前为 1.24.x 系列）；代码不做版本固定，通过运行时能力探测（`--retry-times` 需 1.15+、`--image-parallel-copies` 需 1.17+）兼容新旧版本。**升级 = 重新构建镜像**；需要可复现构建时用 digest 固定基础镜像。
- **版本可见性**：启动时探测一次 `skopeo --version`（工作线程执行、进程级缓存），写入启动日志；`GET /api/ready` 的 `checks.skopeo.version` 字段同步暴露；每次同步的 INFO 日志也带 `skopeo <版本>`。
- **调试输出**：设置 `SKOPEO_DEBUG=1`（或 .env）后，skopeo 命令带全局 `--debug`，输出（stderr 已并入 stdout）实时进入任务日志流并完整存入 SyncLog。注意 debug 输出量大，SyncLog 体积会显著增长，排障后请关闭。

## 验证

```bash
cd backend
python -m pytest tests/ -v
```

关键回归测试位于 `backend/tests/test_sync_engine.py`：
`test_total_attempt_timeout_not_per_line`（验证总超时语义）、
`test_sync_inactivity_timeout`（验证不活动超时与错误信息）、
`test_builtin_retry_probe_cached`（验证探测只执行一次）、
`test_subprocess_start_new_session`（验证进程组隔离）。
