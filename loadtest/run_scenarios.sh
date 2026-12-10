#!/usr/bin/env bash
# Runs every load scenario for each replica count and saves Locust CSVs plus a
# docker stats snapshot per run (CPU and memory per container).
#
# Usage: loadtest/run_scenarios.sh "1 2 4" 120s
# Requires: docker compose stack running, locust installed on the host.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPLICAS="${1:-1 2 4}"
DURATION="${2:-120s}"
HOST="${GATEWAY_URL:-http://localhost:8080}"
USERS=(1 10 25 50 100)
OUT="$ROOT/loadtest/results/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"

for n in $REPLICAS; do
  echo "== scaling stateless services to $n replica(s) =="
  docker compose -f "$ROOT/docker-compose.yml" up -d --no-recreate \
    --scale gateway="$n" --scale embedding="$n" --scale retrieval="$n" --scale generation="$n"
  sleep 20  # let DNS, health checks and model warm-up settle

  for u in "${USERS[@]}"; do
    spawn=$(( u < 5 ? 1 : u / 5 ))
    prefix="$OUT/r${n}_u${u}"
    echo "-- replicas=$n users=$u spawn=$spawn duration=$DURATION"
    locust -f "$ROOT/loadtest/locustfile.py" --headless \
      -u "$u" -r "$spawn" -t "$DURATION" --host "$HOST" \
      --csv "$prefix" --only-summary --stop-timeout 10 || true
    docker stats --no-stream --format "{{.Name}},{{.CPUPerc}},{{.MemUsage}}" \
      > "${prefix}_docker_stats.csv" || true
  done
done

echo "results in $OUT"
echo "plot with: python loadtest/plot_results.py $OUT"
