#!/usr/bin/env bash
# End-to-end sync test on real Docker: two local Registry v2 instances,
# a multi-arch test image, and the real all-in-one MirrorX container.
#
# Verifies the full chain with REAL skopeo (no mocks):
#   docker build --push -> registry:15000
#   MirrorX task (once) -> skopeo copy --all -> registry:15001
#   - task reaches last_status=success
#   - sync_progress (layers/size/architectures) observed while running
#   - sync_progress cleared after completion
#   - source and target digests match
#
# See .zcode/skills/mirrorx-local-e2e/SKILL.md for the background and gotchas.
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

SRC_PORT="${SRC_PORT:-15000}"
DST_PORT="${DST_PORT:-15001}"
UI_PORT="${UI_PORT:-18080}"
SRC_REG="localhost:${SRC_PORT}"
DST_REG="localhost:${DST_PORT}"
BASE_URL="http://localhost:${UI_PORT}"

REGISTRY_IMAGE="registry:2"
MIRRORX_IMAGE="mirrorx:e2e"
BLOB_COUNT=6
BLOB_MB=40
TMP_DIR="$(mktemp -d)"

CONTAINER_SRC="e2e-registry-src"
CONTAINER_DST="e2e-registry-dst"
CONTAINER_MX="e2e-mirrorx"
BUILDER_CREATED=0

cleanup() {
    local exit_code=$?
    trap - EXIT
    if [ "$exit_code" -ne 0 ]; then
        echo "[ERROR] E2E failed; container logs follow."
        docker logs "$CONTAINER_MX" 2>&1 | tail -40 || true
    fi
    docker rm -f "$CONTAINER_MX" "$CONTAINER_SRC" "$CONTAINER_DST" >/dev/null 2>&1 || true
    if [ "$BUILDER_CREATED" -eq 1 ]; then
        docker buildx rm mirrorx-e2e-builder >/dev/null 2>&1 || true
    fi
    docker rmi -f "$MIRRORX_IMAGE" >/dev/null 2>&1 || true
    docker rmi -f "${SRC_REG}/source/testapp:v1" >/dev/null 2>&1 || true
    rm -rf "$TMP_DIR"
    exit "$exit_code"
}
trap cleanup EXIT

for tool in docker curl dd; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "[ERROR] Required command not found: $tool"
        exit 1
    fi
done
docker info >/dev/null

for port in "$SRC_PORT" "$DST_PORT" "$UI_PORT"; do
    if curl -s -o /dev/null --connect-timeout 1 "http://localhost:${port}/" 2>/dev/null; then
        echo "[ERROR] Port ${port} is already in use; pick another via SRC_PORT/DST_PORT/UI_PORT."
        exit 1
    fi
done

echo "[1/7] Starting Registry v2 (source :${SRC_PORT}, destination :${DST_PORT})"
docker run -d --name "$CONTAINER_SRC" -p "${SRC_PORT}:5000" "$REGISTRY_IMAGE" >/dev/null
docker run -d --name "$CONTAINER_DST" -p "${DST_PORT}:5000" "$REGISTRY_IMAGE" >/dev/null
for port in "$SRC_PORT" "$DST_PORT"; do
    for ((i = 1; i <= 30; i++)); do
        if curl -fsS -o /dev/null "http://localhost:${port}/v2/" 2>/dev/null; then break; fi
        sleep 0.5
    done
    curl -fsS -o /dev/null "http://localhost:${port}/v2/" || { echo "[ERROR] registry :${port} not ready"; exit 1; }
done

echo "[2/7] Building multi-arch test image (COPY-only layers, no qemu emulation)"
for i in $(seq 1 "$BLOB_COUNT"); do
    dd if=/dev/urandom of="$TMP_DIR/data${i}.bin" bs=1M count="$BLOB_MB" status=none
done
cat > "$TMP_DIR/Dockerfile" <<EOF
FROM alpine:3.20
EOF
for i in $(seq 1 "$BLOB_COUNT"); do
    echo "COPY data${i}.bin /data/blob${i}" >> "$TMP_DIR/Dockerfile"
done

ARCH_MODE="multi"
if ! docker buildx build --platform linux/amd64,linux/arm64 --push \
        -t "${SRC_REG}/source/testapp:v1" "$TMP_DIR" 2>"$TMP_DIR/buildx.err"; then
    echo "        default builder rejected multi-platform; creating a docker-container builder"
    docker buildx create --name mirrorx-e2e-builder --driver docker-container --use >/dev/null
    BUILDER_CREATED=1
    if ! docker buildx build --platform linux/amd64,linux/arm64 --push \
            -t "${SRC_REG}/source/testapp:v1" "$TMP_DIR" 2>>"$TMP_DIR/buildx.err"; then
        echo "        multi-arch unavailable ($(tail -2 "$TMP_DIR/buildx.err" | tr '\n' ' ')); falling back to linux/amd64 only"
        ARCH_MODE="single"
        docker buildx build --platform linux/amd64 --push \
            -t "${SRC_REG}/source/testapp:v1" "$TMP_DIR" >/dev/null
    fi
fi
docker buildx rm mirrorx-e2e-builder >/dev/null 2>&1 || true
BUILDER_CREATED=0
echo "        pushed ${SRC_REG}/source/testapp:v1 (${ARCH_MODE}-arch, $((BLOB_COUNT * BLOB_MB + 8))MB approx per variant)"

echo "[3/7] Building the all-in-one MirrorX image"
docker build --build-arg VERSION=e2e -t "$MIRRORX_IMAGE" "$PROJECT_DIR" >/dev/null

echo "[4/7] Starting MirrorX container on :${UI_PORT}"
docker run -d --name "$CONTAINER_MX" -p "${UI_PORT}:80" \
    --add-host host.docker.internal:host-gateway \
    "$MIRRORX_IMAGE" >/dev/null
for ((i = 1; i <= 60; i++)); do
    if curl -fsS -o /dev/null "$BASE_URL/api/ready" 2>/dev/null; then break; fi
    sleep 1
done
curl -fsS "$BASE_URL/api/ready" | grep -q '"skopeo"' || { echo "[ERROR] MirrorX not ready"; exit 1; }

echo "[5/7] Creating a once task (source -> destination)"
CREATE_BODY=$(cat <<EOF
{
  "source_image": "host.docker.internal:${SRC_PORT}/source/testapp:v1",
  "target_image": "host.docker.internal:${DST_PORT}/mirror/testapp:v1",
  "task_type": "once",
  "status": "active",
  "src_tls_verify": false,
  "dest_tls_verify": false
}
EOF
)
TASK_ID=$(curl -fsS -X POST "$BASE_URL/api/tasks" \
    -H "Content-Type: application/json" -d "$CREATE_BODY" \
    | grep -o '"id":[0-9]*' | head -1 | cut -d: -f2)
echo "        task #$TASK_ID created and queued"

echo "[6/7] Polling task until terminal (capturing sync_progress)"
PROGRESS_FIRST=""
PROGRESS_MAX=0
PROGRESS_SAMPLES=0
FINAL_STATUS=""
for ((i = 0; i < 600; i++)); do
    body="$(curl -fsS "$BASE_URL/api/tasks/$TASK_ID" 2>/dev/null)" || { sleep 0.3; continue; }
    status="$(printf '%s' "$body" | grep -o '"last_status":"[a-z]*"' | head -1 | cut -d'"' -f4)"
    if printf '%s' "$body" | grep -q '"sync_progress":{'; then
        PROGRESS_SAMPLES=$((PROGRESS_SAMPLES + 1))
        pct="$(printf '%s' "$body" | grep -o '"percent":[0-9]*' | head -1 | cut -d: -f2)"
        if [ -n "$pct" ] && [ "$pct" -gt "$PROGRESS_MAX" ]; then PROGRESS_MAX="$pct"; fi
        if [ -z "$PROGRESS_FIRST" ]; then
            PROGRESS_FIRST="$(printf '%s' "$body" | grep -o '"sync_progress":{[^}]*}' | head -1)"
        fi
    fi
    case "$status" in
        success|failed|cancelled) FINAL_STATUS="$status"; break ;;
    esac
    sleep 0.3
done
if [ -z "$FINAL_STATUS" ]; then
    echo "[ERROR] Task did not reach a terminal state within 180s"
    exit 1
fi
echo "        final last_status=$FINAL_STATUS, progress samples=$PROGRESS_SAMPLES, max percent=$PROGRESS_MAX"

echo "[7/7] Verifying result"
FAIL=0

if [ "$FINAL_STATUS" != "success" ]; then
    echo "[FAIL] task did not succeed"
    FAIL=1
else
    echo "[OK] task succeeded"
fi

if [ "$PROGRESS_SAMPLES" -eq 0 ]; then
    echo "[WARN] no sync_progress observed (sync finished before first poll, or inspect probe failed)"
elif [ "$PROGRESS_MAX" -le 0 ]; then
    echo "[FAIL] sync_progress observed but percent never > 0"
    FAIL=1
else
    echo "[OK] progress observed: max=${PROGRESS_MAX}%"
    echo "     first sample: $PROGRESS_FIRST"
fi

FINAL_BODY="$(curl -fsS "$BASE_URL/api/tasks/$TASK_ID")"
if printf '%s' "$FINAL_BODY" | grep -q '"sync_progress":null'; then
    echo "[OK] sync_progress cleared after completion"
else
    echo "[FAIL] sync_progress still present after completion"
    FAIL=1
fi

ACCEPT='Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json'
SRC_DIGEST="$(curl -fsSI -H "$ACCEPT" "http://${SRC_REG}/v2/source/testapp/manifests/v1" | tr -d '\r' | grep -i '^docker-content-digest:' | awk '{print $2}')"
DST_TAGS="$(curl -fsS "http://${DST_REG}/v2/mirror/testapp/tags/list")"
DST_DIGEST="$(curl -fsSI -H "$ACCEPT" "http://${DST_REG}/v2/mirror/testapp/manifests/v1" | tr -d '\r' | grep -i '^docker-content-digest:' | awk '{print $2}')"

if printf '%s' "$DST_TAGS" | grep -q '"v1"'; then
    echo "[OK] destination registry has mirror/testapp:v1"
else
    echo "[FAIL] destination tags: $DST_TAGS"
    FAIL=1
fi

if [ -n "$SRC_DIGEST" ] && [ "$SRC_DIGEST" = "$DST_DIGEST" ]; then
    echo "[OK] digests match: $SRC_DIGEST"
else
    echo "[FAIL] digest mismatch: src=$SRC_DIGEST dst=$DST_DIGEST"
    FAIL=1
fi

echo ""
if [ "$FAIL" -eq 0 ]; then
    echo "[PASS] local end-to-end sync test passed (arch mode: $ARCH_MODE)"
else
    echo "[FAILED] local end-to-end sync test"
fi
exit "$FAIL"
