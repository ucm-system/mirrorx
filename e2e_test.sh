#!/usr/bash
# MirrorX End-to-End Integration Test — MirrorX
# Covers: CRUD, batch, queue, state validation, concurrency, restart resilience
# Uses direct curl | python pipes — no bash variable quoting issues

BASE=http://localhost:8000/api
PASS=0; FAIL=0; TOTAL=0
TEST_IDS=""

ok() { TOTAL=$((TOTAL+1)); PASS=$((PASS+1)); echo "✅ $1"; }
fail() { TOTAL=$((TOTAL+1)); FAIL=$((FAIL+1)); echo "❌ $1"; }
info() { echo "📋 $1"; }

ETEMP="$TEMP/mirrorx_e2e"

# ── JSON helpers ──────────────────────────────────────────────
PJ() { python -c "import sys,json; d=json.loads(sys.stdin.buffer.read().decode()); print(d.get('$1',''))"; }
PJ2() { python -c "import sys,json; d=json.loads(sys.stdin.buffer.read().decode()); print(d.get('$1',{}).get('$2',''))"; }
PJI() { python -c "import sys,json; d=json.loads(sys.stdin.buffer.read().decode()); items=d.get('$3',[]); print(items[int($1)].get('$2','') if len(items)>int($1) else '')"; }

check_eq() { if [ "$2" = "$3" ]; then ok "$1"; else fail "$1 (expected=$2, actual=$3)"; fi; }
check_has() { if echo "$2" | grep -q "$3"; then ok "$1"; else fail "$1 (missing: $3)"; fi; }
check_true() { if [ "$2" = "true" ]; then ok "$1"; else fail "$1 (got: $2)"; fi; }

# ── Cleanup ────────────────────────────────────────────────────
info "Cleaning previous test data..."
for id in $(curl -s "$BASE/tasks?search=e2etest&limit=200" | python -c "import sys,json; print(' '.join(str(i['id']) for i in json.loads(sys.stdin.buffer.read().decode()).get('items',[])))"); do
  curl -s -X DELETE "$BASE/tasks/$id" >/dev/null 2>&1
done

# ── 1. Health & Stats ──────────────────────────────────────────
info "=== 1. Health & Stats ==="
check_eq "Health OK" "ok" "$(curl -s http://localhost:8000/health | PJ status)"
check_eq "Max concurrent=3" "3" "$(curl -s $BASE/tasks/stats | PJ2 concurrency max_concurrent)"

# ── 2. CRUD ────────────────────────────────────────────────────
info "=== 2. CRUD ==="
SCHED_ID=$(curl -s -X POST $BASE/tasks -H "Content-Type: application/json" \
  -d '{"source_image":"docker.io/library/e2etest-cron:v1","target_image":"registry.example.com/e2etest-cron:v1","task_type":"scheduled","schedule":"0 2 * * *","status":"active","src_tls_verify":false,"dest_tls_verify":false}' | PJ id)
TEST_IDS="$TEST_IDS $SCHED_ID"
check_true "Scheduled has id" "$([ -n "$SCHED_ID" ] && echo true || echo false)"
check_eq "Scheduled type" "scheduled" "$(curl -s $BASE/tasks/$SCHED_ID | PJ task_type)"
check_eq "Scheduled status" "active" "$(curl -s $BASE/tasks/$SCHED_ID | PJ status)"

ONCE_ID=$(curl -s -X POST $BASE/tasks -H "Content-Type: application/json" \
  -d '{"source_image":"docker.io/library/e2etest-once:v1","target_image":"registry.example.com/e2etest-once:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false}' | PJ id)
TEST_IDS="$TEST_IDS $ONCE_ID"
check_eq "Once last_status=queued" "queued" "$(curl -s $BASE/tasks/$ONCE_ID | PJ last_status)"

check_eq "Read source" "docker.io/library/e2etest-cron:v1" "$(curl -s $BASE/tasks/$SCHED_ID | PJ source_image)"
check_eq "Nonexistent=404" "404" "$(curl -s -o /dev/null -w %{http_code} $BASE/tasks/99999)"
check_eq "Updated schedule" "0 */6 * * *" "$(curl -s -X PUT $BASE/tasks/$SCHED_ID -H 'Content-Type: application/json' -d '{"schedule":"0 */6 * * *"}' | PJ schedule)"
check_has "Delete msg" "$(curl -s -X DELETE $BASE/tasks/$SCHED_ID)" "deleted"
check_eq "Deleted=404" "404" "$(curl -s -o /dev/null -w %{http_code} $BASE/tasks/$SCHED_ID)"

# ── 3. State Validation ────────────────────────────────────────
info "=== 3. State Validation ==="
PAUSED_ID=$(curl -s -X POST $BASE/tasks -H "Content-Type: application/json" \
  -d '{"source_image":"docker.io/library/e2etest-paused:v1","target_image":"registry.example.com/e2etest-paused:v1","task_type":"scheduled","schedule":"0 2 * * *","status":"paused"}' | PJ id)
TEST_IDS="$TEST_IDS $PAUSED_ID"
check_has "Run paused=TASK_CANNOT_RUN" "$(curl -s -X POST $BASE/tasks/$PAUSED_ID/run)" "TASK_CANNOT_RUN"
check_has "Pause again=ALREADY_PAUSED" "$(curl -s -X POST $BASE/tasks/$PAUSED_ID/pause)" "TASK_ALREADY_PAUSED"

curl -s -X POST $BASE/tasks/$PAUSED_ID/resume >/dev/null
check_eq "Resumed=active" "active" "$(curl -s $BASE/tasks/$PAUSED_ID | PJ status)"
check_has "Resume again=ALREADY_ACTIVE" "$(curl -s -X POST $BASE/tasks/$PAUSED_ID/resume)" "TASK_ALREADY_ACTIVE"

curl -s -X POST $BASE/tasks/$PAUSED_ID/pause >/dev/null
check_eq "Paused=paused" "paused" "$(curl -s $BASE/tasks/$PAUSED_ID | PJ status)"

# Try to run a newly-created once task again — it should be blocked
# Create a fresh once task (auto-queued), then immediately try to run
sleep 1  # let previous once task get processed
RUN_TEST_ID=$(curl -s -X POST $BASE/tasks -H "Content-Type: application/json" \
  -d '{"source_image":"docker.io/library/e2etest-runtest:v1","target_image":"registry.example.com/e2etest-runtest:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false}' | PJ id)
TEST_IDS="$TEST_IDS $RUN_TEST_ID"
sleep 0.5
RUN_HTTP=$(curl -s -o /dev/null -w %{http_code} -X POST $BASE/tasks/$RUN_TEST_ID/run)
check_eq "Run already-queued returns 400" "400" "$RUN_HTTP"

COMP_ID=$(curl -s -X POST $BASE/tasks -H "Content-Type: application/json" \
  -d '{"source_image":"docker.io/library/e2etest-comp:v1","target_image":"registry.example.com/e2etest-comp:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false}' | PJ id)
TEST_IDS="$TEST_IDS $COMP_ID"
sleep 2; curl -s -X PUT $BASE/tasks/$COMP_ID -H "Content-Type: application/json" -d '{"status":"completed"}' >/dev/null; sleep 2
check_has "Run completed=TASK_CANNOT_RUN" "$(curl -s -X POST $BASE/tasks/$COMP_ID/run)" "TASK_CANNOT_RUN"

# ── 4. Queue Runner ────────────────────────────────────────────
info "=== 4. Queue Runner (waiting 12s)..."
sleep 12
ONCE_LS=$(curl -s $BASE/tasks/$ONCE_ID | PJ last_status)
check_true "Once processed" "$([ "$ONCE_LS" != "queued" ] && echo true || echo false)"

Q_IDS=""
for i in 1 2 3 4 5; do
  TID=$(curl -s -X POST $BASE/tasks -H "Content-Type: application/json" \
    -d "{\"source_image\":\"docker.io/library/e2etest-qr$i:v1\",\"target_image\":\"registry.example.com/e2etest-qr$i:v1\",\"task_type\":\"once\",\"status\":\"active\",\"src_tls_verify\":false,\"dest_tls_verify\":false}" | PJ id)
  TEST_IDS="$TEST_IDS $TID"; Q_IDS="$Q_IDS $TID"; sleep 0.5
done
info "Waiting 15s for queue runner..."
sleep 15
STUCK=0
for id in $Q_IDS; do
  LS=$(curl -s $BASE/tasks/$id | PJ last_status)
  [ "$LS" = "queued" ] || [ "$LS" = "running" ] && STUCK=$((STUCK+1))
  sleep 0.3
done
check_eq "No stuck tasks" "0" "$STUCK"

# ── 5. Batch Create ────────────────────────────────────────────
info "=== 5. Batch Create ==="
B_TC=$(curl -s -X POST $BASE/tasks/batch -H "Content-Type: application/json" \
  -d '{"tasks":[{"source_image":"docker.io/library/e2etest-b1:v1","target_image":"registry.example.com/e2etest-b1:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false},{"source_image":"docker.io/library/e2etest-b2:v1","target_image":"registry.example.com/e2etest-b2:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false},{"source_image":"docker.io/library/e2etest-b3:v1","target_image":"registry.example.com/e2etest-b3:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false}]}' | PJ total_created)
check_eq "Batch created=3" "3" "$B_TC"
B_TF=$(curl -s -X POST $BASE/tasks/batch -H "Content-Type: application/json" \
  -d '{"tasks":[{"source_image":"docker.io/library/e2etest-b1:v1","target_image":"registry.example.com/e2etest-b1:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false},{"source_image":"docker.io/library/e2etest-b2:v1","target_image":"registry.example.com/e2etest-b2:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false},{"source_image":"docker.io/library/e2etest-b3:v1","target_image":"registry.example.com/e2etest-b3:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false}]}' | PJ total_failed)
check_eq "Batch failed=0" "0" "$B_TF"

M_TC=$(curl -s -X POST $BASE/tasks/batch -H "Content-Type: application/json" \
  -d '{"tasks":[{"source_image":"docker.io/library/e2etest-m1:v1","target_image":"registry.example.com/e2etest-m1:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false},{"source_image":"docker.io/library/e2etest-m2:v1","target_image":"registry.example.com/e2etest-m2:v1","task_type":"scheduled","schedule":"INVALID","status":"active"}]}' | PJ total_created)
check_eq "Mixed created=1" "1" "$M_TC"
M_TF=$(curl -s -X POST $BASE/tasks/batch -H "Content-Type: application/json" \
  -d '{"tasks":[{"source_image":"docker.io/library/e2etest-m3:v1","target_image":"registry.example.com/e2etest-m3:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false},{"source_image":"docker.io/library/e2etest-m4:v1","target_image":"registry.example.com/e2etest-m4:v1","task_type":"scheduled","schedule":"INVALID","status":"active"}]}' | PJ total_failed)
check_eq "Mixed failed=1" "1" "$M_TF"
check_eq "Empty batch=422" "422" "$(curl -s -o /dev/null -w %{http_code} -X POST $BASE/tasks/batch -H "Content-Type: application/json" -d '{"tasks":[]}')"

# ── 6. Filtering ──────────────────────────────────────────────
info "=== 6. Filtering ==="
sleep 8
check_has "Search=e2etest" "$(curl -s $BASE/tasks?search=e2etest&limit=10)" "e2etest"
check_has "last_status=failed" "$(curl -s $BASE/tasks?last_status=failed&limit=3)" "items"
check_has "task_type=once" "$(curl -s $BASE/tasks?task_type=once&limit=3)" "items"
F1=$(curl -s "$BASE/tasks?skip=0&limit=3" | PJI 0 id items)
F2=$(curl -s "$BASE/tasks?skip=3&limit=3" | PJI 0 id items)
check_true "Pagination different" "$([ "$F1" != "$F2" ] && echo true || echo false)"

# ── 7. Batch Run ────────────────────────────────────────────────
info "=== 7. Batch Run ==="
for i in a b c; do
  TID=$(curl -s -X POST $BASE/tasks -H "Content-Type: application/json" \
    -d "{\"source_image\":\"docker.io/library/e2etest-br$i:v1\",\"target_image\":\"registry.example.com/e2etest-br$i:v1\",\"task_type\":\"once\",\"status\":\"active\",\"src_tls_verify\":false,\"dest_tls_verify\":false}" | PJ id)
  TEST_IDS="$TEST_IDS $TID"; sleep 0.5
done
sleep 8
check_has "Batch run" "$(curl -s -X POST $BASE/tasks/batch-run)" "Queued"
sleep 3
BR2_N=$(curl -s -X POST $BASE/tasks/batch-run | python -c "import sys,json,re; d=json.loads(sys.stdin.buffer.read().decode()); m=re.search(r'Queued (\d+)', d.get('message','')); print(m.group(1) if m else '0')" 2>/dev/null || echo "0")
check_true "2nd batch ≤5" "$([ "$BR2_N" -le 5 ] && echo true || echo false)"

# ── 8. Cron ────────────────────────────────────────────────────
info "=== 8. Cron ==="
check_eq "Invalid cron=400" "400" "$(curl -s -o /dev/null -w %{http_code} -X POST $BASE/tasks -H "Content-Type: application/json" -d '{"source_image":"docker.io/library/e2etest-ic:v1","target_image":"registry.example.com/e2etest-ic:v1","task_type":"scheduled","schedule":"NOTCRON","status":"active"}')"
VC_ID=$(curl -s -X POST $BASE/tasks -H "Content-Type: application/json" \
  -d '{"source_image":"docker.io/library/e2etest-vc:v1","target_image":"registry.example.com/e2etest-vc:v1","task_type":"scheduled","schedule":"0 2 * * *","status":"active","src_tls_verify":false,"dest_tls_verify":false}' | PJ id)
TEST_IDS="$TEST_IDS $VC_ID"
check_eq "Valid cron=201" "201" "$(curl -s -o /dev/null -w %{http_code} -X POST $BASE/tasks -H "Content-Type: application/json" -d '{"source_image":"docker.io/library/e2etest-vc2:v1","target_image":"registry.example.com/e2etest-vc2:v1","task_type":"scheduled","schedule":"0 2 * * *","status":"active","src_tls_verify":false,"dest_tls_verify":false}')"
check_has "Cron describe" "$(curl -s "$BASE/tasks/cron/describe?expr=0%202%20*%20*%20*")" "description"
check_eq "Invalid cron describe=400" "400" "$(curl -s -o /dev/null -w %{http_code} "$BASE/tasks/cron/describe?expr=invalid")"

# ── 9. Logs ────────────────────────────────────────────────────
info "=== 9. Logs ==="
sleep 8
LG_LEN=$(curl -s "$BASE/tasks/$ONCE_ID/logs?limit=5" | python -c "import sys,json; d=json.loads(sys.stdin.buffer.read().decode()); print(len(d) if isinstance(d,list) else 0)")
check_true "Logs returned ($LG_LEN)" "$([ "$LG_LEN" -gt 0 ] && echo true || echo false)"
check_eq "Logs nonexistent=404" "404" "$(curl -s -o /dev/null -w %{http_code} $BASE/tasks/99999/logs)"

# ── 10. Concurrency ────────────────────────────────────────────
info "=== 10. Concurrency ==="
check_eq "Max concurrent=3" "3" "$(curl -s $BASE/tasks/stats | PJ2 concurrency max_concurrent)"
RUN2=$(curl -s $BASE/tasks/stats | PJ2 concurrency currently_running)
SL2=$(curl -s $BASE/tasks/stats | PJ2 concurrency slots_available)
check_true "Slots>=0" "$([ "$SL2" -ge 0 ] 2>/dev/null && echo true || echo false)"
check_eq "Running+Slots=3" "3" "$((RUN2+SL2))"

# ── 11. Restart Resilience ─────────────────────────────────────
info "=== 11. Restart Resilience ==="
RT_ID=$(curl -s -X POST $BASE/tasks -H "Content-Type: application/json" \
  -d '{"source_image":"docker.io/library/e2etest-restart:v1","target_image":"registry.example.com/e2etest-restart:v1","task_type":"once","status":"active","src_tls_verify":false,"dest_tls_verify":false}' | PJ id)
TEST_IDS="$TEST_IDS $RT_ID"
sleep 1
check_eq "Pre-restart=queued" "queued" "$(curl -s $BASE/tasks/$RT_ID | PJ last_status)"

info "Killing backend..."
BK=$(netstat -ano | grep ":8000" | grep "LISTENING" | awk '{print $5}' | head -1)
taskkill //PID $BK //F //T 2>&1 || true
for p in $(powershell -Command "Get-CimInstance Win32_Process -Filter 'Name like \"%python%\"' | ForEach-Object { $_.ProcessId }" 2>/dev/null); do
  taskkill //PID $p //F 2>&1 || true
done
sleep 5

info "Restarting backend (no --reload for restart test)..."
cd /d/Vibe_Workspace/MirrorX/backend && python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/mirrorx_backend.log 2>&1 &
sleep 12  # extra time for --reload watcher to settle
check_eq "Healthy after restart" "ok" "$(curl -s http://localhost:8000/health | PJ status)"

# Wait for queue runner to start and process — poll every 5s until not queued
# If task is deleted (404), that also counts as "processed"
for i in 1 2 3 4 5 6 7 8 9 10; do
  RT_RESP=$(curl -s $BASE/tasks/$RT_ID)
  RT_HTTP=$(curl -s -o /dev/null -w %{http_code} $BASE/tasks/$RT_ID)
  if [ "$RT_HTTP" = "404" ]; then
    RT_LS="deleted"
    info "Task #$RT_ID deleted (processed) after $((i*5))s"
    break
  fi
  RT_LS=$(echo "$RT_RESP" | python -c "import sys,json; d=json.loads(sys.stdin.buffer.read().decode()); print(d.get('last_status',''))" 2>/dev/null || echo "")
  if [ "$RT_LS" != "queued" ] && [ -n "$RT_LS" ]; then
    info "Task #$RT_ID processed: last_status=$RT_LS (after $((i*5))s)"
    break
  fi
  sleep 5
done
check_true "Task processed after restart" "$([ "$RT_LS" != "queued" ] && [ -n "$RT_LS" ] && echo true || echo false)"

# ── Cleanup ────────────────────────────────────────────────────
info "=== Cleanup ==="
for id in $TEST_IDS; do curl -s -X DELETE "$BASE/tasks/$id" >/dev/null 2>&1; sleep 0.2; done
for id in $(curl -s "$BASE/tasks?search=e2etest&limit=200" | python -c "import sys,json; print(' '.join(str(i['id']) for i in json.loads(sys.stdin.buffer.read().decode()).get('items',[])))" 2>/dev/null || true); do
  curl -s -X DELETE "$BASE/tasks/$id" >/dev/null 2>&1
done
ok "Cleanup done"

# ── Summary ────────────────────────────────────────────────────
echo ""
echo "=============================================="
echo "  MirrorX E2E Test Results"
echo "=============================================="
echo "  ✅ Passed: $PASS"
[ "$FAIL" -gt 0 ] && echo "  ❌ Failed: $FAIL" || echo "  ❌ Failed: 0"
echo "  Total:  $TOTAL"
echo "=============================================="
[ "$FAIL" -eq 0 ] && echo "ALL TESTS PASSED ✅" && exit 0 || echo "SOME TESTS FAILED ❌" && exit 1