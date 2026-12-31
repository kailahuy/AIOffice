#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT_DIR/.local-stack"
mkdir -p "$LOG_DIR"

start_once() {
  local name="$1"
  local port="$2"
  shift 2
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "$name already listening on $port"
    return
  fi
  echo "Starting $name..."
  "$@" >"$LOG_DIR/$name.log" 2>&1 &
  echo $! >"$LOG_DIR/$name.pid"
}

start_worker_once() {
  local pid_file="$LOG_DIR/worker.pid"
  if [[ -f "$pid_file" ]]; then
    local pid
    pid="$(cat "$pid_file")"
    if kill -0 "$pid" 2>/dev/null; then
      echo "worker already running as PID $pid"
      return
    fi
  fi
  echo "Starting worker..."
  (
    cd "$ROOT_DIR/backend"
    exec env \
      AUTH_MODE=oidc \
      AUTH_OIDC_ISSUER=http://127.0.0.1:8081 \
      AUTH_OIDC_AUDIENCE=avco-local \
      AUTH_OIDC_JWKS_URL=http://127.0.0.1:8081/.well-known/jwks.json \
      AUTH_OIDC_TENANT_CLAIM=tenant_id \
      AUTH_OIDC_ROLE_CLAIM=role \
      REDIS_DSN=redis://127.0.0.1:6379/0 \
      .venv/bin/arq app.worker.WorkerSettings
  ) >"$LOG_DIR/worker.log" 2>&1 &
  echo $! >"$pid_file"
}

wait_for() {
  local name="$1"
  local url="$2"
  local seconds="${3:-60}"
  for _ in $(seq 1 "$seconds"); do
    if curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then
      echo "$name is ready."
      return 0
    fi
    sleep 1
  done
  echo "$name did not become ready: $url" >&2
  tail -n 40 "$LOG_DIR/$name.log" >&2 || true
  return 1
}

start_once redis 6379 redis-server --bind 127.0.0.1 --protected-mode yes --save ""
start_once oidc 8081 "$ROOT_DIR/backend/.venv/bin/python" "$ROOT_DIR/scripts/local_oidc.py"

if command -v ollama >/dev/null 2>&1; then
  start_once ollama 11434 ollama serve
fi

for _ in $(seq 1 30); do
  if redis-cli ping >/dev/null 2>&1 && curl -fsS http://127.0.0.1:8081/.well-known/jwks.json >/dev/null; then
    break
  fi
  sleep 1
done

export AUTH_MODE=oidc
export AUTH_OIDC_ISSUER=http://127.0.0.1:8081
export AUTH_OIDC_AUDIENCE=avco-local
export AUTH_OIDC_JWKS_URL=http://127.0.0.1:8081/.well-known/jwks.json
export AUTH_OIDC_TENANT_CLAIM=tenant_id
export AUTH_OIDC_ROLE_CLAIM=role
export REDIS_DSN=redis://127.0.0.1:6379/0

cd "$ROOT_DIR/backend"
.venv/bin/alembic upgrade head
start_once api 8000 env \
  AUTH_MODE=oidc \
  AUTH_OIDC_ISSUER=http://127.0.0.1:8081 \
  AUTH_OIDC_AUDIENCE=avco-local \
  AUTH_OIDC_JWKS_URL=http://127.0.0.1:8081/.well-known/jwks.json \
  AUTH_OIDC_TENANT_CLAIM=tenant_id \
  AUTH_OIDC_ROLE_CLAIM=role \
  REDIS_DSN=redis://127.0.0.1:6379/0 \
  .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
start_worker_once
cd "$ROOT_DIR/frontend"
start_once frontend 4200 npm start

wait_for api http://127.0.0.1:8000/health 60
wait_for frontend http://127.0.0.1:4200/ 150
TOKEN="$(curl -fsS http://127.0.0.1:8081/token/admin | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"
curl -fsS -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/system/status >/dev/null

cat <<EOF
AVCO local full stack is running.
UI: http://localhost:4200
OIDC discovery: $AUTH_OIDC_ISSUER/.well-known/openid-configuration
Token endpoints:
  admin:  http://127.0.0.1:8081/token/admin
  member: http://127.0.0.1:8081/token/member
  viewer: http://127.0.0.1:8081/token/viewer
Logs: $LOG_DIR

Copy an access_token from one endpoint into the AVCO task dialog API key field.
EOF
