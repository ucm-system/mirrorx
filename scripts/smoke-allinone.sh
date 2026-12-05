#!/usr/bin/env bash
# Build the production all-in-one image and verify its public entry points.
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
RUN_ID="${GITHUB_RUN_ID:-local}"
RUN_ATTEMPT="${GITHUB_RUN_ATTEMPT:-1}"
IMAGE="mirrorx-allinone-smoke:${RUN_ID}-${RUN_ATTEMPT}-$$"
CONTAINER="mirrorx-allinone-smoke-${RUN_ID}-${RUN_ATTEMPT}-$$"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
TMP_DIR="$(mktemp -d)"

cleanup() {
    local exit_code=$?
    trap - EXIT
    if [ "$exit_code" -ne 0 ] && docker inspect "$CONTAINER" >/dev/null 2>&1; then
        echo "[ERROR] Smoke test failed; container logs follow."
        docker logs "$CONTAINER" 2>&1 || true
    fi
    docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
    rm -rf "$TMP_DIR"
    exit "$exit_code"
}
trap cleanup EXIT

for tool in docker curl; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "[ERROR] Required command not found: $tool"
        exit 1
    fi
done
docker info >/dev/null

check_endpoint() {
    local path="$1"
    local expected_status="$2"
    local expected_content_type="$3"
    shift 3

    local safe_name="${path//\//_}"
    local body_file="$TMP_DIR/${safe_name}.body"
    local result status content_type expected_body

    if ! result="$(curl --silent --show-error \
        --connect-timeout 5 --max-time 30 \
        --output "$body_file" \
        --write-out $'%{http_code}\t%{content_type}' \
        "$BASE_URL$path")"; then
        echo "[ERROR] $path request failed"
        return 1
    fi
    IFS=$'\t' read -r status content_type <<< "$result"

    if [ "$status" != "$expected_status" ]; then
        echo "[ERROR] $path returned HTTP $status (expected $expected_status)"
        head -c 500 "$body_file" || true
        echo ""
        return 1
    fi
    if [[ "$content_type" != "$expected_content_type"* ]]; then
        echo "[ERROR] $path returned Content-Type '$content_type' (expected '$expected_content_type...')"
        return 1
    fi
    for expected_body in "$@"; do
        if ! grep -Fq -- "$expected_body" "$body_file"; then
            echo "[ERROR] $path body does not contain: $expected_body"
            head -c 500 "$body_file" || true
            echo ""
            return 1
        fi
    done

    echo "[OK] $path -> $status, $content_type"
}

echo "[INFO] Building $IMAGE"
docker build \
    --build-arg "PIP_INDEX_URL=$PIP_INDEX_URL" \
    --build-arg "VERSION=smoke" \
    --tag "$IMAGE" \
    "$PROJECT_DIR"

echo "[INFO] Starting $CONTAINER"
docker run --detach \
    --name "$CONTAINER" \
    --publish 127.0.0.1::80 \
    "$IMAGE" >/dev/null

PORT="$(docker port "$CONTAINER" 80/tcp)"
PORT="${PORT##*:}"
if [[ ! "$PORT" =~ ^[0-9]+$ ]]; then
    echo "[ERROR] Could not determine the published HTTP port"
    exit 1
fi
BASE_URL="http://127.0.0.1:$PORT"

echo "[INFO] Waiting for database, scheduler, and skopeo readiness"
READY=false
for ((attempt = 1; attempt <= 120; attempt++)); do
    if [ "$(docker inspect --format '{{.State.Running}}' "$CONTAINER" 2>/dev/null)" != "true" ]; then
        echo "[ERROR] Container exited before becoming ready"
        exit 1
    fi
    if curl --silent --fail --connect-timeout 2 --max-time 5 \
        --output "$TMP_DIR/readiness-poll.json" \
        "$BASE_URL/api/ready" 2>/dev/null; then
        READY=true
        break
    fi
    sleep 1
done
if [ "$READY" != "true" ]; then
    echo "[ERROR] /api/ready did not return HTTP 200 within 120 seconds"
    exit 1
fi

# Swagger UI and ReDoc may load browser assets from a CDN; only their HTML is checked.
check_endpoint / 200 text/html '<div id="root"></div>' 'MirrorX'
check_endpoint /api 200 application/json '"service":"MirrorX"' '"llms_full":"/llms-full.txt"'
check_endpoint /health 200 application/json '"status":"ok"' '"version":"smoke"'
check_endpoint /api/ready 200 application/json '"status":"ok"' '"database"' '"scheduler"' '"skopeo"'
check_endpoint /docs 200 text/html 'Swagger UI' 'swagger-ui'
check_endpoint /redoc 200 text/html 'ReDoc' 'redoc'
check_endpoint /openapi.json 200 application/json '"openapi":' '"/api/ready"' '"/api/agent/import"' 'text/event-stream'
check_endpoint /llms.txt 200 text/plain 'MirrorX' '/llms-full.txt'
check_endpoint /llms-full.txt 200 text/plain 'MirrorX' '/api/agent/import'

echo "[OK] All-in-one smoke test passed"
