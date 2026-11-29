#!/usr/bin/env bash
# shellcheck disable=SC2015,SC2016
# SC2015: pass() always succeeds, so "cond && pass || fail" is a safe if/else.
# SC2016: single-quoted $POSTGRES_* must expand inside the postgres container, not on the host.
# Runs the six verification checks from the capstone brief against the Docker Compose stack.
#
#   ./scripts/verify_stack.sh all      # 1, 2, 3, 5, 6, then 4 (4 deletes all data, so it runs last)
#   ./scripts/verify_stack.sh 3        # a single check
#
# Requires: docker compose v2, curl, python3 (for JSON parsing). Exit code = number of failed checks.
# With the bundled model server: COMPOSE_FILE=compose.yaml:compose.ollama.yaml ./scripts/verify_stack.sh all
# Timeouts (seconds) can be raised for slow CPU inference: HEALTH_TIMEOUT (default 300), PROCESS_TIMEOUT (300).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

DC="docker compose"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-300}"
PROCESS_TIMEOUT="${PROCESS_TIMEOUT:-300}"
SERVICES=(postgres qdrant redis mock-erp agent streamlit-ui)
TAG="${IMAGE_TAG:-1.0.0}"
API="http://localhost:8000"
FAILED=0

say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
pass() { printf '  \033[32mPASS\033[0m %s\n' "$*"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; FAILED=$((FAILED + 1)); }
info() { printf '       %s\n' "$*"; }

sql() {  # run a query as the postgres superuser inside the postgres container
  $DC exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$1"' _ "$1" 2>/dev/null | tr -d '[:space:]'
}

qdrant_points() {
  curl -s localhost:6333/collections/invoice_chunks 2>/dev/null |
    python3 -c 'import sys,json
try: print(json.load(sys.stdin)["result"]["points_count"] or 0)
except Exception: print(0)'
}

wait_healthy() {
  local deadline=$((SECONDS + ${1:-240}))
  while [ $SECONDS -lt $deadline ]; do
    local healthy=0
    for s in "${SERVICES[@]}"; do
      [ "$($DC ps --format '{{.Health}}' "$s" 2>/dev/null)" = "healthy" ] && healthy=$((healthy + 1))
    done
    [ $healthy -eq ${#SERVICES[@]} ] && return 0
    sleep 5
  done
  return 1
}

wait_processed() {  # wait until N invoices reached a terminal or review state
  local want=$1 deadline=$((SECONDS + ${2:-300}))
  while [ $SECONDS -lt $deadline ]; do
    local n
    n=$(sql "SELECT count(*) FROM audit.invoice_audit WHERE processing_status IN ('completed','awaiting_review','failed')")
    [ "${n:-0}" -ge "$want" ] && return 0
    sleep 5
  done
  return 1
}

ask() {  # POST a question to the RAG endpoint, print route|sources|answer
  curl -s -X POST "$API/rag/query" -H 'content-type: application/json' \
       -d "{\"question\": \"$1\"}" |
    python3 -c 'import sys,json; r=json.load(sys.stdin); print(r.get("route"), len(r.get("sources") or []), r.get("answer","")[:160].replace("\n"," "), sep="|")'
}

# ---------------------------------------------------------------------------------------------
check1() {
  say "Check 1 - single-command startup from a clean state"
  $DC down -v --remove-orphans >/dev/null 2>&1
  if ! $DC up --build -d; then fail "docker compose up --build -d failed"; return; fi
  if wait_healthy "$HEALTH_TIMEOUT"; then pass "all six services report healthy"; else fail "not all services became healthy"; fi
  $DC ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
}

check2() {
  say "Check 2 - end-to-end processing"
  cp data/samples/INV-2026-1001_global-freight_en.pdf \
     data/samples/FAC-2026-0457_transportes-ibericos_es.docx \
     data/samples/RE-2026-7781_spedition-mueller_de_scan.png \
     data/samples/scan_copy_of_invoice_1001.pdf data/incoming/
  if ! wait_processed 3 "$PROCESS_TIMEOUT"; then fail "invoices were not processed within ${PROCESS_TIMEOUT}s"; return; fi
  $DC exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT invoice_number, extraction_method, source_language, translation_method, recommendation, processing_status FROM audit.invoice_audit ORDER BY invoice_number"'
  [ "$(sql "SELECT count(*) FROM audit.invoice_audit WHERE raw_extracted_text IS NOT NULL")" -ge 3 ] \
    && pass "raw text extracted and stored (PDF, DOCX, OCR scan)" || fail "raw text missing"
  [ "$(sql "SELECT count(*) FROM audit.invoice_audit WHERE source_language IN ('es','de') AND translated_text IS NOT NULL")" -ge 2 ] \
    && pass "non-English invoices translated" || fail "translation missing"
  [ "$(sql "SELECT count(*) FROM audit.discrepancies")" -ge 1 ] \
    && pass "discrepancies against the ERP recorded" || fail "no discrepancies recorded"
  $DC logs mock-erp 2>/dev/null | grep -q 'GET /po/' \
    && pass "ERP data fetched over HTTP from mock-erp" || fail "no GET /po/ seen in mock-erp logs"
  [ "$(sql "SELECT count(*) FROM audit.validation_runs")" -ge 3 ] \
    && pass "reports stored in PostgreSQL (audit.validation_runs)" || fail "reports missing in PostgreSQL"
  $DC exec -T agent sh -c 'ls /data/files/reports/*/run-001/report.html' >/dev/null 2>&1 \
    && pass "report files written (JSON/HTML/CSV)" || fail "report files missing"
  [ "$(sql "SELECT count(*) FROM audit.file_events WHERE event_type='duplicate_skipped'")" -ge 1 ] \
    && pass "renamed duplicate detected by checksum and skipped" || fail "duplicate was not detected"
}

check3() {
  say "Check 3 - persistence across restart (docker compose down, volumes kept)"
  local before_inv before_runs before_points after_inv after_runs after_points
  before_inv=$(sql "SELECT count(*) FROM audit.invoice_audit")
  before_runs=$(sql "SELECT count(*) FROM audit.validation_runs")
  before_points=$(qdrant_points)
  info "before: invoices=$before_inv runs=$before_runs vectors=$before_points"
  $DC down
  $DC up -d
  wait_healthy "$HEALTH_TIMEOUT" || { fail "stack did not come back healthy"; return; }
  sleep 5
  after_inv=$(sql "SELECT count(*) FROM audit.invoice_audit")
  after_runs=$(sql "SELECT count(*) FROM audit.validation_runs")
  after_points=$(qdrant_points)
  info "after:  invoices=$after_inv runs=$after_runs vectors=$after_points"
  [ "$before_inv" = "$after_inv" ] && [ "$before_inv" -gt 0 ] && pass "audit trail intact" || fail "audit trail changed"
  [ "$before_runs" = "$after_runs" ] && pass "nothing was reprocessed" || fail "runs changed after restart"
  [ "$before_points" = "$after_points" ] && [ "$after_points" -gt 0 ] && pass "vector index intact" || fail "vector index lost"
  local answer
  answer=$(ask "Why was invoice RE-2026-7781 rejected?")
  info "RAG: $answer"
  [[ "$answer" == rag\|[1-9]* ]] && pass "RAG answers about a previously indexed invoice" || fail "RAG did not answer from the index"
}

check4() {
  say "Check 4 - deliberate data loss (docker compose down -v)"
  $DC down -v
  $DC up -d
  wait_healthy "$HEALTH_TIMEOUT" || { fail "stack did not come back healthy"; return; }
  local inv points
  inv=$(sql "SELECT count(*) FROM audit.invoice_audit")
  points=$(qdrant_points)
  info "invoices=$inv vectors=$points"
  [ "$inv" = "0" ] && pass "audit trail is empty" || fail "audit trail still has $inv rows"
  [ "$points" = "0" ] && pass "vector index is empty" || fail "vector index still has $points points"
  info "-v removed the named volumes postgres-data, qdrant-data and invoice-files; without -v they survive."
}

check5() {
  say "Check 5 - no secrets in images"
  local secrets=() leaks=0
  while IFS='=' read -r key value; do
    [[ "$key" =~ (PASSWORD|TOKEN|SECRET|KEY)$ ]] && [ ${#value} -ge 8 ] && secrets+=("$value")
  done < <(cat env/*.env 2>/dev/null | grep -vE '^\s*#')
  for svc in agent mock-erp streamlit-ui; do
    local image="ai-invoice-auditor/$svc:$TAG" history
    history=$(docker history --no-trunc "$image" 2>/dev/null; docker image inspect "$image" --format '{{json .Config.Env}}' 2>/dev/null)
    [ -z "$history" ] && { fail "$image not found"; continue; }
    for s in "${secrets[@]}"; do grep -qF -- "$s" <<<"$history" && { leaks=$((leaks + 1)); fail "$image contains a secret value"; }; done
    grep -qiE '(AWS_SECRET_ACCESS_KEY|_PASSWORD|LANGFUSE_SECRET_KEY)=' <<<"$history" && { leaks=$((leaks + 1)); fail "$image sets a credential variable"; }
    local user
    user=$(docker image inspect "$image" --format '{{.Config.User}}')
    [ "$user" = "app" ] && pass "$image runs as non-root user '$user'" || fail "$image runs as '${user:-root}'"
  done
  [ $leaks -eq 0 ] && pass "no secret values or credential variables in any image layer"
  info "inspect manually with: docker history ai-invoice-auditor/agent:$TAG --no-trunc"
}

check6() {
  say "Check 6 - service-name resolution from inside the agent container"
  for host in postgres qdrant mock-erp redis; do
    local ip
    ip=$($DC exec -T agent getent hosts "$host" | awk '{print $1}')
    [ -n "$ip" ] && pass "$host resolves to $ip (by service name)" || fail "$host does not resolve"
  done
  $DC exec -T agent env | grep -E '^(POSTGRES_HOST|QDRANT_URL|REDIS_URL|MOCK_ERP_URL)=' | sed 's/^/       /'
  if $DC exec -T agent env | grep -E '^(POSTGRES_HOST|QDRANT_URL|REDIS_URL|MOCK_ERP_URL)=' | grep -qE 'localhost|127\.0\.0\.1|[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+'; then
    fail "a dependency is addressed by localhost or IP"
  else
    pass "no dependency is addressed by localhost or a hard-coded IP"
  fi
  local boundary
  boundary=$($DC exec -T agent python -c "
import psycopg
from invoice_auditor.settings import get_settings
try:
    with psycopg.connect(get_settings().database_dsn) as c: c.execute('SELECT 1 FROM erp.vendors')
    print('READABLE')
except Exception as e: print('DENIED' if 'permission denied' in str(e) else e)" 2>&1 | tail -1)
  [ "$boundary" = "DENIED" ] && pass "agent cannot read erp tables directly (service boundary enforced by grants)" \
    || fail "agent can read the erp schema directly ($boundary)"
}

case "${1:-all}" in
  1) check1 ;; 2) check2 ;; 3) check3 ;; 4) check4 ;; 5) check5 ;; 6) check6 ;;
  all) check1; check2; check3; check5; check6; check4 ;;
  *) echo "usage: $0 [all|1|2|3|4|5|6]" >&2; exit 2 ;;
esac

say "Result"
[ $FAILED -eq 0 ] && echo "  all checks passed" || echo "  $FAILED check(s) failed"
exit $FAILED
