---
name: mirrorx-local-e2e
description: Run a full end-to-end MirrorX sync test on real Docker with two local Registry v2 instances and real skopeo (progress/metadata included). Use when validating sync, progress, or metadata changes without a cloud registry.
---

# MirrorX 本地端到端同步测试（双 Registry v2）

目的：在没有外部 registry、没有 k8s 的机器上，用 Docker 完整验证一次真实同步链路——
真实 skopeo copy、真实 `sync_progress`（层数/大小/多架构）、真实落库与终态。

运行：`bash scripts/local-e2e.sh`（可传 `SRC_PORT/DST_PORT/UI_PORT` 换端口）。
脚本自动完成：起两个 `registry:2` → 构建多架构测试镜像并 push 到源仓 → 构建/启动
All-in-one 容器 → 创建 `once` 任务 → 轮询任务直到终态 → 断言（见下）。

## 拓扑

```
docker buildx --push ──> registry:15000 (source)
                                │ host.docker.internal:15000
                          MirrorX 容器 (skopeo copy --all)
                                │ host.docker.internal:15001
                          registry:15001 (destination) ──> 校验 digest 一致
```

## 关键经验（踩过的坑）

1. **容器访问宿主 registry**：用 `host.docker.internal`；`docker run` 时加
   `--add-host host.docker.internal:host-gateway`（Docker Desktop 自带，Linux 必需）。
2. **纯 HTTP registry**：`registry:2` 默认无 TLS。docker CLI 对 `localhost` 自动视为
   insecure，可直接 push；skopeo 侧通过任务的 `src_tls_verify=false` /
   `dest_tls_verify=false` 生成 `--src-tls-verify=false` 等参数，无需改守护进程配置。
3. **多架构测试镜像**：`docker buildx build --platform linux/amd64,linux/arm64 --push`。
   - Docker Desktop 的 containerd 镜像存储下默认 builder 即可多平台；老环境会报
     "multi-platform not supported for the docker driver"，此时 `docker buildx create
     --driver docker-container --use` 再试（脚本已自动兜底）。
   - **层构建用 `COPY` 而不是 `RUN dd`**：arm64 变体在 qemu 模拟下执行 RUN 极慢，
     COPY 只做文件打包，双平台构建秒级完成。
4. **进度语义（多架构分母）**：`skopeo copy --all` 复制 index 里**全部平台**的 blob。
   进度分母必须对**所有子清单的层数求和**（逐个 `inspect --raw <ref>@<digest>`，上限
   24 个、任一失败回退默认变体），否则分子跨平台累加而分母只有默认变体，第一个平台
   没同步完 percent 就到 99。raw 子清单 JSON 的层大小键是小写 `size`（OCI 规范），而
   `skopeo inspect` 的 `LayersData` 是大写 `Size`——两者都要兼容。
5. **`LayersData` 键名是大写**：skopeo 按 Go 结构体序列化，真实输出是
   `"LayersData": [{"MIMEType": ..., "Digest": ..., "Size": 106, ...}]`（`Size` 大写）。
   解析层大小时必须兼容大写键（代码已同时接受 `Size`/`size`）。第一次 E2E 时
   `size_bytes` 全为 0 就是这个原因。
6. **skopeo 官方镜像自带 ENTRYPOINT**：`quay.io/skopeo/stable` 的 ENTRYPOINT 是
   `skopeo`，`docker run ... skopeo copy ...` 会变成 `skopeo skopeo copy` 报错；命令里
   不要带前缀。
7. **sync_progress 只在运行中存在**：任务结束后字段回归 `null`（脚本会断言这一点）。
   inspect 探针失败（如 registry 不支持、超时）会静默降级——若 E2E 全程没采到样本，
   先看 `skopeo inspect` 是否失败，再怀疑轮询太稀。
8. **观察窗口**：本地环回传输很快，小镜像同步 <1s 可能采不到样本。测试镜像用
   6×40MB 随机数据层（urandom 不可压缩，registry 存的是真实大小），配合 0.3s 轮询
   基本能采到多个样本。
9. **临时性**：registry 数据存在容器内（无 volume），`docker rm` 即全部清理，不会污染。
10. **容器 DNS 与宿主机不一致（CN 网络坑）**：Docker Desktop 容器的 DNS 走 VPNkit，
    对部分外网域名（`*.docker.io`、镜像源的重定向 blob 域名如
    `cloudfront-docker-cf.mrs.1ms.run`）会 11s 超时——表现为 skopeo inspect 卡死、
    copy 零输出。宿主机 curl 却能通。解法：`docker run --dns 223.5.5.5 --dns 119.29.29.29`
    （阿里/腾讯公共 DNS），DNS 降到毫秒级。排查顺序：先容器内 `curl -w "%{time_appconnect}"`
    测 API 域名（token/清单）再测 blob 域名（API 快 ≠ blob 快，很多镜像源 blob 走 307
    重定向到 CDN 域名），最后对比宿主机行为。

## 脚本断言清单

- 任务 `last_status == success`
- 观察到 `sync_progress`（percent > 0；脚本打印首个样本与最大百分比）
- 完成后 `sync_progress == null`
- 目标 registry `GET /v2/mirror/testapp/tags/list` 包含 `v1`
- 源/目标 manifest `Docker-Content-Digest` 一致（跨 arch 用 index Accept 头）

## 扩展方向

- 加一条 scheduled 任务验证 cron 入队（无需等真实触发，可直接再 POST 一次）。
- 用 `POST /api/agent/import` 走 Agent 简化导入，验证 `queued` 语义。
- 失败注入：把 `target_image` 指到不存在的仓库（401/404 场景），验证 webhook 与
  失败持久化（需配 `WEBHOOK_URL` 才有通知断言）。
