#!/usr/bin/env bash
# Blocks until the gateway reports ready (all downstream services answer) or times out.
set -euo pipefail
GATEWAY="${GATEWAY_URL:-http://localhost:8080}"
TIMEOUT="${1:-300}"
for ((i = 0; i < TIMEOUT; i += 5)); do
  if curl -fsS "$GATEWAY/readyz" >/dev/null 2>&1; then
    echo "stack is ready at $GATEWAY"
    exit 0
  fi
  sleep 5
done
echo "stack not ready after ${TIMEOUT}s; check: docker compose ps && docker compose logs gateway" >&2
exit 1
