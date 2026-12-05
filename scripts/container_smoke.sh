#!/usr/bin/env bash
set -euo pipefail

IMAGE="${IMAGE:-evidence-platform:smoke}"
PORT="${PORT:-18080}"
TOKEN="${EP_ADMIN_TOKEN:-$(openssl rand -base64 32)}"
DATA_VOLUME="${DATA_VOLUME:-evidence_smoke_data}"

cleanup() {
  docker rm -f evidence-platform-smoke >/dev/null 2>&1 || true
  docker volume rm "$DATA_VOLUME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker build -t "$IMAGE" .
docker volume create "$DATA_VOLUME" >/dev/null
docker run -d --name evidence-platform-smoke \
  -p "$PORT:8080" \
  -e EP_ADMIN_TOKEN="$TOKEN" \
  -e EP_DATA=/data/server \
  -e EVIDENCE_HOME=/data/engine \
  -e EP_MEMORY_DIR=/data/memory \
  -e EP_BASE_URL="http://127.0.0.1:$PORT" \
  -v "$DATA_VOLUME:/data" \
  "$IMAGE" >/dev/null

for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$PORT/api/health" >/tmp/evidence-smoke-health.json 2>/dev/null; then
    cat /tmp/evidence-smoke-health.json
    echo
    exit 0
  fi
  sleep 1
done

echo "health check did not become ready" >&2
docker logs evidence-platform-smoke >&2 || true
exit 1