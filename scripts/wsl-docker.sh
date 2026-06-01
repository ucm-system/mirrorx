#!/bin/bash
# Docker wrapper for WSL
# This script allows using Windows Docker Desktop from WSL

# Try different Docker connection methods
if [ -S /var/run/docker.sock ]; then
    # Standard socket exists, use it
    docker "$@"
elif [ -S /mnt/wsl/docker-host/shared-sockets/docker.sock ]; then
    # WSL specific socket
    DOCKER_HOST=unix:///mnt/wsl/docker-host/shared-sockets/docker.sock docker "$@"
else
    # Fall back to Windows Docker via PowerShell
    powershell.exe -Command "docker $@"
fi