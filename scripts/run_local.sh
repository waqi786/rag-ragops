#!/usr/bin/env bash
# Runs the whole system on your own machine WITHOUT Docker (Linux, macOS, or Git Bash/WSL on Windows).
# Uses an on-disk Qdrant (QDRANT_URLS=local:...). Single process per Qdrant folder, so the
# ingestion step runs first, and the online services start after it finishes.
#
# Usage: scripts/run_local.sh            (after: python -m venv .venv && pip install -r requirements-dev.txt)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PY="${PYTHON:-$ROOT/.venv/bin/python}"
[ -x "$PY" ] || PY="$(command -v python3 || command -v python)"

if [ -f .env ]; then set -a; . ./.env; set +a; fi

export QDRANT_URLS="${QDRANT_URLS:-local:$ROOT/data/qdrant_local}"
export MANIFEST_DB="${MANIFEST_DB:-$ROOT/data/state/manifest.db}"
export INCOMING_DIR="${INCOMING_DIR:-$ROOT/data/sample}"
export EMBEDDING_URL=http://127.0.0.1:8001
export RETRIEVAL_URL=http://127.0.0.1:8002
export GENERATION_URL=http://127.0.0.1:8003
export LLM_BASE_URL="${LLM_BASE_URL:-http://127.0.0.1:8004/v1}"
export MOCK_LLM_LATENCY_MS="${MOCK_LLM_LATENCY_MS:-50}"
export EMBEDDING_THREADS="${EMBEDDING_THREADS:-2}"
export LOG_LEVEL="${LOG_LEVEL:-INFO}"

mkdir -p logs data/state data/qdrant_local
PIDS="$ROOT/logs/pids"
: > "$PIDS"

start() {  # name module port
  if curl -fsS "http://127.0.0.1:$3/healthz" >/dev/null 2>&1; then
    echo "port $3 is already in use by another service. Run scripts/stop_local.sh first." >&2
    exit 1
  fi
  nohup "$PY" -m uvicorn "$2" --host 127.0.0.1 --port "$3" > "logs/$1.log" 2>&1 &
  local pid=$!
  echo "$pid" >> "$PIDS"
  echo "started $1 on port $3 (pid $pid)"
  LAST_PID=$pid
}

wait_ready() {  # pid port name
  echo "waiting for $3 to answer health checks..."
  for _ in $(seq 1 200); do
    kill -0 "$1" 2>/dev/null || { echo "$3 exited early; see logs/$3.log" >&2; exit 1; }
    curl -fsS "http://127.0.0.1:$2/healthz" >/dev/null 2>&1 && return 0
    sleep 3
  done
  echo "$3 did not become ready; see logs/$3.log" >&2
  exit 1
}

if [[ "$LLM_BASE_URL" == *"127.0.0.1:8004"* ]]; then
  start mock-llm app.services.mock_llm:app 8004
  wait_ready "$LAST_PID" 8004 mock-llm
fi
start embedding app.services.embedding:app 8001
wait_ready "$LAST_PID" 8001 embedding

echo "== ingesting documents from $INCOMING_DIR =="
"$PY" -m app.ingestion.worker --once 2>&1 | tee logs/ingestion.log || echo "(some documents failed to parse; see logs/ingestion.log)"

start retrieval app.services.retrieval:app 8002
wait_ready "$LAST_PID" 8002 retrieval
start generation app.services.generation:app 8003
wait_ready "$LAST_PID" 8003 generation
start gateway app.services.gateway:app 8000
wait_ready "$LAST_PID" 8000 gateway

echo
echo "Ready. Ask a question:"
echo "  curl -s -X POST http://127.0.0.1:8000/query -H 'Content-Type: application/json' -d '{\"question\": \"What risks are covered under the motor insurance policy?\"}'"
echo "Stop everything with: scripts/stop_local.sh"
