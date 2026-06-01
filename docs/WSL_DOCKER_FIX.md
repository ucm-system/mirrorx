# WSL Docker 连接问题解决方案

## 问题原因

Docker Desktop在Windows上运行，但WSL无法连接到Docker daemon。这是因为WSL和Windows的Docker环境隔离。

## 解决方案

### 方案1：启用Docker Desktop的WSL集成（推荐）

1. 打开Docker Desktop
2. 进入 Settings → Resources → WSL Integration
3. 启用 "Enable integration with my default WSL distro"
4. 选择你的WSL发行版（例如Ubuntu）
5. 点击 "Apply & Restart"

完成后，在WSL中运行：
```bash
docker --version
docker ps
```

### 方案2：使用Docker Desktop的Windows路径

在WSL中，可以通过特殊路径访问Windows的Docker：

```bash
# 检查Docker Desktop是否运行
powershell.exe -Command "docker ps"

# 或者直接使用Windows的docker命令
/mnt/c/Program\ Files/Docker/Docker/resources/bin/docker.exe ps
```

### 方案3：在WSL中安装独立的Docker

如果你想在WSL中使用独立的Docker守护进程：

```bash
# 在WSL中安装Docker
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh

# 启动Docker服务
sudo service docker start

# 或者使用systemd（如果你的WSL支持）
sudo systemctl start docker
```

**注意**：这种方法会运行一个独立的Docker守护进程，与Windows的Docker Desktop分离。

### 方案4：使用Docker上下文切换

Docker Desktop会创建一个上下文供WSL使用：

```bash
# 查看可用上下文
docker context ls

# 使用desktop-linux上下文
docker context use desktop-linux

# 或者使用default上下文
docker context use default
```

### 快速验证命令

在WSL中运行这些命令诊断：

```bash
# 1. 检查Docker命令是否存在
which docker

# 2. 检查Docker socket路径
ls -la /var/run/docker.sock

# 3. 检查Docker版本
docker --version

# 4. 测试连接
docker info

# 5. 检查Docker Desktop的WSL集成
cat ~/.docker/config.json
```

## 推荐操作步骤

1. 首先尝试方案1（启用WSL集成）- 这是最简单的方法
2. 如果不工作，检查Docker Desktop设置
3. 临时方案：使用Windows的docker命令（方案2）

## 在MirrorX项目中使用

MirrorX项目不需要在WSL中运行Docker容器。它只需要：
- skopeo工具（用于镜像同步）
- Python和Node.js运行环境

所以Docker在WSL中不工作也不会影响MirrorX的开发。如果需要Docker：
- 可以在Windows上运行：`docker build -t mirrorx:latest .`
- 然后在WSL中测试其他功能