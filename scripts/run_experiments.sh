#!/usr/bin/env bash
# Parameter study required by the assignment (section 7.2):
#   A) chunk size 256 / 512 / 1024 tokens (overlap 10%, top-k 5)
#   B) overlap 0% / 10% / 20% (chunk 512, top-k 5)
#   C) top-k 3 / 5 / 10 (chunk 512, overlap 10%)
# Each chunk/overlap setting gets its own Qdrant collection, so indexes never mix.
# Results: eval/results/<run>/summary.json, then figures via plot_results.py --experiments.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
GATEWAY="${GATEWAY_URL:-http://localhost:8080}"
COMPOSE=(docker compose -f "$ROOT/docker-compose.yml")

index() {  # collection chunk overlap
  # Exit code 1 means some files failed to parse (expected for broken test files); keep going.
  "${COMPOSE[@]}" run --rm --no-deps ingestion-worker \
    python -m app.ingestion.worker --once --collection "$1" --chunk-size "$2" --overlap-pct "$3" || true
}

evaluate() {  # run_name collection top_k
  python "$ROOT/eval/run_eval.py" --gateway "$GATEWAY" --run-name "$1" --collection "$2" --top-k "$3"
}

echo "== A: chunk size =="
for c in 256 512 1024; do
  index "policies_c${c}_o10" "$c" 10
  evaluate "chunk${c}_o10_k5" "policies_c${c}_o10" 5
done

echo "== B: overlap =="
index "policies_c512_o0" 512 0
evaluate "chunk512_o0_k5" "policies_c512_o0" 5
index "policies_c512_o20" 512 20
evaluate "chunk512_o20_k5" "policies_c512_o20" 5

echo "== C: top-k (reuses the chunk512_o10 collection) =="
for k in 3 10; do
  evaluate "chunk512_o10_k${k}" "policies_c512_o10" "$k"
done

echo "== figures =="
python "$ROOT/loadtest/plot_results.py" --experiments "$ROOT/eval/results" || true
