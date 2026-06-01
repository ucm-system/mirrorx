#!/usr/bin/env bash
# ── Container Image Sync System - API Examples ─────────────────
# Run against a local backend: uvicorn app.main:app --port 8000
# ────────────────────────────────────────────────────────────────

BASE_URL="${BASE_URL:-http://localhost:8000/api}"

echo "===== Health Check ====="
curl -s "$BASE_URL/../health" | python3 -m json.tool

echo ""
echo "===== 1. Create a sync task ====="
curl -s -X POST "$BASE_URL/tasks" \
  -H "Content-Type: application/json" \
  -d '{
    "source_image": "docker.io/library/nginx:latest",
    "source_proxy": "",
    "target_image": "harbor.local/library/nginx:latest",
    "target_proxy": "",
    "schedule": "0 2 * * *",
    "status": "active"
  }' | python3 -m json.tool

echo ""
echo "===== 2. Create another task (with proxy) ====="
curl -s -X POST "$BASE_URL/tasks" \
  -H "Content-Type: application/json" \
  -d '{
    "source_image": "docker.io/library/redis:7-alpine",
    "source_proxy": "http://proxy:7890",
    "target_image": "harbor.local/library/redis:7-alpine",
    "target_proxy": "http://proxy1:8890",
    "schedule": "*/30 * * * *",
    "status": "active"
  }' | python3 -m json.tool

echo ""
echo "===== 3. List all tasks ====="
curl -s "$BASE_URL/tasks" | python3 -m json.tool

echo ""
echo "===== 4. Get a specific task ====="
curl -s "$BASE_URL/tasks/1" | python3 -m json.tool

echo ""
echo "===== 5. Update a task ====="
curl -s -X PUT "$BASE_URL/tasks/1" \
  -H "Content-Type: application/json" \
  -d '{
    "schedule": "0 3 * * *"
  }' | python3 -m json.tool

echo ""
echo "===== 6. Manually trigger a sync ====="
curl -s -X POST "$BASE_URL/tasks/1/run" | python3 -m json.tool

echo ""
echo "===== 7. Pause a task ====="
curl -s -X POST "$BASE_URL/tasks/1/pause" | python3 -m json.tool

echo ""
echo "===== 8. Resume a task ====="
curl -s -X POST "$BASE_URL/tasks/1/resume" | python3 -m json.tool

echo ""
echo "===== 9. View logs for a task ====="
curl -s "$BASE_URL/tasks/1/logs?limit=10" | python3 -m json.tool

echo ""
echo "===== 10. Batch run all active tasks ====="
curl -s -X POST "$BASE_URL/tasks/batch-run" | python3 -m json.tool

echo ""
echo "===== 11. Delete a task ====="
curl -s -X DELETE "$BASE_URL/tasks/1" | python3 -m json.tool
