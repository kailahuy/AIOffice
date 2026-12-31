#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT_DIR/.local-stack"

for service in frontend api worker ollama oidc; do
  pid_file="$LOG_DIR/$service.pid"
  if [[ ! -f "$pid_file" ]]; then
    continue
  fi
  pid="$(cat "$pid_file")"
  if kill -0 "$pid" 2>/dev/null; then
    echo "Stopping $service ($pid)"
    kill "$pid"
  fi
  rm -f "$pid_file"
done

echo "AVCO local full stack stopped. Redis is preserved because it may be shared."
