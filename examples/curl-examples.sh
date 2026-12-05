#!/usr/bin/env bash
# MirrorX API examples. Review IDs, registry names, and commented actions before use.
# Direct backend start: cd backend && python -m uvicorn app.main:app --port 8000
# Complete automation semantics: frontend/public/llms-full.txt (or /llms-full.txt on the web origin).

set -euo pipefail

# BASE_URL includes the /api prefix. For the all-in-one README example, use
# BASE_URL=http://localhost:8080/api and ROOT_URL=http://localhost:8080.
BASE_URL="${BASE_URL:-http://localhost:8000/api}"
ROOT_URL="${ROOT_URL:-${BASE_URL%/api}}"
TASK_ID="${TASK_ID:-1}"          # Replace with an actual scheduled task ID.
AGENT_TASK_ID="${AGENT_TASK_ID:-2}"  # Replace with results[0].task_id from import.
PARENT_ID="${PARENT_ID:-3}"      # Replace with an actual repo parent task ID.

# Requires python3 only for readable JSON. Remove the pipes if it is unavailable.
json_pp() {
  python3 -m json.tool
}

printf '\n===== Service discovery and API references =====\n'
curl -sS "$ROOT_URL/api" | json_pp
printf 'OpenAPI: %s/openapi.json\nSwagger: %s/docs\nReDoc: %s/redoc\n' \
  "$ROOT_URL" "$ROOT_URL" "$ROOT_URL"
printf 'Agent guide: %s/llms-full.txt\n' "$ROOT_URL"

printf '\n===== Liveness, readiness, and Agent capacity =====\n'
curl -sS "$BASE_URL/health" | json_pp
curl -sS "$BASE_URL/ready" | json_pp
curl -sS "$BASE_URL/agent/health" | json_pp

printf '\n===== Cron description (live backend, Asia/Shanghai) =====\n'
curl -sS --get "$BASE_URL/tasks/cron/describe" \
  --data-urlencode 'expr=0 2 * * *' | json_pp

printf '\n===== Create a scheduled task (TLS verification enabled) =====\n'
curl -sS -X POST "$BASE_URL/tasks" \
  -H 'Content-Type: application/json' \
  -H 'X-Request-ID: curl-create-scheduled-1' \
  -d '{
    "source_image": "docker.io/library/nginx:latest",
    "target_image": "harbor.example.com/mirror/nginx:latest",
    "task_type": "scheduled",
    "schedule": "0 2 * * *",
    "status": "active",
    "src_tls_verify": true,
    "dest_tls_verify": true
  }' | json_pp

printf '\n===== Create a second scheduled task; no obsolete proxy task fields =====\n'
# Configure global HTTP_PROXY/HTTPS_PROXY/NO_PROXY or deployment-level
# SKOPEO_SRC_PROXY/SKOPEO_DEST_PROXY instead of source_proxy/target_proxy fields.
curl -sS -X POST "$BASE_URL/tasks" \
  -H 'Content-Type: application/json' \
  -d '{
    "source_image": "docker.io/library/redis:7-alpine",
    "target_image": "harbor.example.com/mirror/redis:7-alpine",
    "task_type": "scheduled",
    "schedule": "*/30 * * * *",
    "status": "active",
    "src_tls_verify": true,
    "dest_tls_verify": true
  }' | json_pp

printf '\n===== Agent import: create active once tasks WITHOUT queueing =====\n'
# Up to 100 images. Check success, queued, task_id, and error for every result.
# The omitted default target is only registry.example.com/your-project (placeholder).
# Agent imports default both TLS verification flags to false; use regular tasks when
# verified TLS is required. execute=true would queue each new task exactly once.
curl -sS -X POST "$BASE_URL/agent/import" \
  -H 'Content-Type: application/json' \
  -H 'X-Request-ID: curl-agent-import-1' \
  -d '{
    "images": [
      "docker.io/library/alpine:3.22",
      "docker.io/library/busybox:latest"
    ],
    "target_registry": "harbor.example.com/mirror",
    "execute": false
  }' | json_pp

printf '\n===== List/filter tasks and inspect one task =====\n'
curl -sS "$BASE_URL/tasks?skip=0&limit=50&status=active&search=nginx" | json_pp
curl -sS "$BASE_URL/tasks/$TASK_ID" | json_pp
curl -sS "$BASE_URL/tasks/stats" | json_pp

printf '\n===== Partial update =====\n'
curl -sS -X PUT "$BASE_URL/tasks/$TASK_ID" \
  -H 'Content-Type: application/json' \
  -d '{"schedule": "0 3 * * *"}' | json_pp

printf '\n===== Pause/resume a scheduled task =====\n'
curl -sS -X POST "$BASE_URL/tasks/$TASK_ID/pause" | json_pp
curl -sS -X POST "$BASE_URL/tasks/$TASK_ID/resume" | json_pp

printf '\n===== Agent status and persisted logs =====\n'
curl -sS "$BASE_URL/agent/status/$AGENT_TASK_ID" | json_pp
curl -sS "$BASE_URL/tasks/$AGENT_TASK_ID/logs?limit=50" | json_pp

# Queue an unqueued Agent task (execute=false) or manually queue another eligible task.
# Success means queued, not synchronized. Do not repeat /run after execute=true import.
# curl -sS -X POST "$BASE_URL/tasks/$AGENT_TASK_ID/run" | json_pp

# Poll until last_status is not queued/running; terminal values include success,
# failed, cancelled, and completed. Then inspect the persisted logs above.
# curl -sS "$BASE_URL/agent/status/$AGENT_TASK_ID" | json_pp

# Live SSE: line events followed by done. done is not proof of sync success.
# curl -N -sS -H 'Accept: text/event-stream' \
#   "$BASE_URL/tasks/$AGENT_TASK_ID/logs/stream"

# Cancel only a currently queued/running task; pause separately to stop future cron.
# curl -sS -X POST "$BASE_URL/tasks/$AGENT_TASK_ID/cancel" | json_pp

printf '\n===== Repo task example (scheduled; no immediate discovery) =====\n'
# Uncomment to create. target_repo is a PREFIX: the source relative path is appended.
# curl -sS -X POST "$BASE_URL/tasks" \
#   -H 'Content-Type: application/json' \
#   -d '{
#     "source_repo": "quay.io/ascend/vllm-ascend",
#     "target_repo": "harbor.example.com/mirror",
#     "task_type": "repo",
#     "repo_scope": "image",
#     "tag_filter": "^v[0-9]+",
#     "schedule": "0 3 * * *",
#     "status": "active",
#     "src_tls_verify": true,
#     "dest_tls_verify": true
#   }' | json_pp

# Manually queue discovery/expansion; force_full skips the target-side tag diff.
# curl -sS -X POST "$BASE_URL/tasks/$PARENT_ID/run?force_full=false" | json_pp
# curl -sS -X POST "$BASE_URL/tasks/$PARENT_ID/run?force_full=true" | json_pp

# Parent success means expansion succeeded, not that every child copy completed.
# curl -sS "$BASE_URL/tasks?parent_id=$PARENT_ID&limit=100" | json_pp
# curl -sS -X POST "$BASE_URL/tasks/$PARENT_ID/children/cancel" | json_pp
# curl -sS -X POST "$BASE_URL/tasks/$PARENT_ID/children/delete" | json_pp

printf '\n===== Batch create: inspect per-item partial failures =====\n'
# Repo tasks are rejected per item. Active once tasks created here queue automatically.
# These examples are scheduled tasks, so creation itself does not immediately copy.
curl -sS -X POST "$BASE_URL/tasks/batch" \
  -H 'Content-Type: application/json' \
  -d '{
    "tasks": [
      {
        "source_image": "docker.io/library/nginx:stable-alpine",
        "target_image": "harbor.example.com/mirror/nginx:stable-alpine",
        "task_type": "scheduled",
        "schedule": "0 4 * * *",
        "status": "active"
      },
      {
        "source_image": "docker.io/library/redis:7-alpine",
        "target_image": "harbor.example.com/mirror/redis:7-alpine",
        "task_type": "scheduled",
        "schedule": "invalid-cron",
        "status": "active"
      }
    ]
  }' | json_pp
# Expected HTTP 201 with total_created=1 and total_failed=1. Inspect failed[].

printf '\n===== Queue all eligible active tasks (commented: starts real work) =====\n'
# curl -sS -X POST "$BASE_URL/tasks/batch-run" | json_pp

printf '\n===== Batch cancel/delete: per-item results, 1-500 IDs =====\n'
# curl -sS -X POST "$BASE_URL/tasks/batch-cancel" \
#   -H 'Content-Type: application/json' \
#   -d "{\"ids\": [$TASK_ID, $AGENT_TASK_ID]}" | json_pp

# Deletion removes logs. Repo parent deletion also cancels/deletes all children.
# curl -sS -X POST "$BASE_URL/tasks/batch-delete" \
#   -H 'Content-Type: application/json' \
#   -d "{\"ids\": [$TASK_ID, $AGENT_TASK_ID]}" | json_pp
# curl -sS -X DELETE "$BASE_URL/tasks/$TASK_ID" | json_pp

printf '\nExamples complete. Commented run/SSE/cancel/delete commands were not executed.\n'
printf 'Remember: management APIs have no user authentication; protect the deployment externally.\n'
