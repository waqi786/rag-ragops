#!/usr/bin/env bash
# Reliability tests (assignment section 9). Each scenario injects one failure,
# probes the public API, records what happened, and restores the service.
# Output: loadtest/results/fault_<stamp>.md
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
GATEWAY="${GATEWAY_URL:-http://localhost:8080}"
COMPOSE=(docker compose -f "$ROOT/docker-compose.yml")
OUT="$ROOT/loadtest/results/fault_$(date +%Y%m%d-%H%M%S).md"
mkdir -p "$(dirname "$OUT")"

probe() {  # question -> prints "HTTP_CODE abstained=..."
  local body code
  body=$(curl -s --max-time 90 -w '\n%{http_code}' -X POST "$GATEWAY/query" \
    -H 'Content-Type: application/json' -d "{\"question\": \"$1\"}")
  code=$(echo "$body" | tail -n1)
  echo "$code $(echo "$body" | head -n -1 | tr -d '\n' | cut -c1-160)"
}

record() {  # scenario | expected | observed
  printf '| %s | %s | %s |\n' "$1" "$2" "$3" | tee -a "$OUT"
}

stop_first() { docker stop "$("${COMPOSE[@]}" ps -q "$1" | head -n1)" >/dev/null; }

{
  echo "# Fault-injection results ($(date -Iseconds))"
  echo
  echo "| Scenario | Expected | Observed |"
  echo "|---|---|---|"
} > "$OUT"

Q_RELEVANT="Does home insurance cover theft? What conditions apply?"
Q_IRRELEVANT="What is the price of Bitcoin today?"

echo "1) Embedding replica fails"
stop_first embedding
record "Embedding replica fails" "Requests routed to the remaining replica (HTTP 200)" "$(probe "$Q_RELEVANT")"
"${COMPOSE[@]}" up -d embedding >/dev/null

echo "2) Qdrant node fails"
docker stop "$("${COMPOSE[@]}" ps -q qdrant-node-1)" >/dev/null
record "Qdrant node 1 down (replication factor 2)" "Retrieval continues via other nodes (HTTP 200)" "$(probe "$Q_RELEVANT")"
"${COMPOSE[@]}" start qdrant-node-1 >/dev/null
sleep 15

echo "3) LLM API unavailable"
"${COMPOSE[@]}" stop mock-llm >/dev/null
record "LLM API unavailable" "Bounded retries, then graceful 503 JSON" "$(probe "$Q_RELEVANT")"
"${COMPOSE[@]}" start mock-llm >/dev/null

echo "4) Invalid document uploaded"
printf 'this is not a pdf' > "$ROOT/data/sample/fault_invalid.pdf"
sleep 25
failed_log=$("${COMPOSE[@]}" logs --no-color --since 2m ingestion-worker 2>/dev/null | grep -c '"document failed"' || true)
record "Invalid document uploaded" "Failure logged, ingestion keeps running" "log lines with 'document failed': $failed_log; $(probe "$Q_RELEVANT" | cut -c1-12)"
rm -f "$ROOT/data/sample/fault_invalid.pdf"

echo "5) Duplicate document uploaded"
first_pdf=$(ls "$ROOT"/data/raw/*.pdf 2>/dev/null | head -n1)
if [ -n "$first_pdf" ]; then
  cp "$first_pdf" "$ROOT/data/sample/fault_duplicate.pdf"
  sleep 25
  dup_log=$("${COMPOSE[@]}" logs --no-color --since 2m ingestion-worker 2>/dev/null | grep -c '"reason": "duplicate"' || true)
  record "Duplicate document uploaded" "Not indexed twice (duplicate reason logged)" "duplicate log lines: $dup_log"
  rm -f "$ROOT/data/sample/fault_duplicate.pdf"
else
  record "Duplicate document uploaded" "Not indexed twice" "skipped: no PDF in data/sample"
fi

echo "6) Relevant context unavailable"
record "Relevant context unavailable" "Abstain, no unsupported answer" "$(probe "$Q_IRRELEVANT")"

echo "Results saved to $OUT"
