# ── All-in-one Dockerfile: Based on skopeo official image ──────
# Uses quay.io/skopeo/stable as base, adds Python + nginx + frontend

# ── Stage 1: Frontend build ──────────────────────────────────
FROM node:20-alpine AS frontend-builder
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

# ── Stage 2: Final image (based on skopeo) ───────────────────────
FROM quay.io/skopeo/stable:latest

ARG VERSION=dev
ENV APP_VERSION=$VERSION

# Install Python, nginx, pip dependencies
# Note: skopeo image is based on Fedora 43, use dnf
RUN dnf install -y \
    python3 \
    python3-pip \
    nginx \
    && dnf clean all \
    && rm -f /etc/nginx/conf.d/default.conf \
    && rm -f /etc/nginx/default.d/*.conf

WORKDIR /app

# Install Python deps
# PyPI 官方源在国内网络不稳定（SSL 中断），默认走清华镜像；需要官方源时构建时传
# --build-arg PIP_INDEX_URL=https://pypi.org/simple 覆盖。
COPY backend/requirements.txt .
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip3 install --no-cache-dir -i ${PIP_INDEX_URL} -r requirements.txt

# Copy backend code
COPY backend/app/ ./app/
COPY backend/alembic.ini .
COPY backend/alembic/ ./alembic/

# Copy frontend build
COPY --from=frontend-builder /app/dist /usr/share/nginx/html

# Copy nginx configs
# Fedora's nginx.conf has a default server block that conflicts with ours
# Solution: Override nginx.conf and put our server in conf.d
COPY docker/nginx-fedora-main.conf /etc/nginx/nginx.conf
COPY docker/nginx.conf /etc/nginx/conf.d/mirrorx.conf

# Create data dir for SQLite
RUN mkdir -p /app/data

# Copy start script
COPY docker/start.sh /start.sh
RUN chmod +x /start.sh

EXPOSE 80

# Override skopeo image's ENTRYPOINT (which is 'skopeo')
ENTRYPOINT ["/bin/bash"]

# Health check
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD curl -f http://localhost:80/health || exit 1

CMD ["/start.sh"]