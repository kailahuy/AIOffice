#!/usr/bin/env bash
set -euo pipefail
BASE="${AVCO_URL:-http://127.0.0.1:8000}"
curl -fsS "$BASE/health"
echo
curl -fsS "$BASE/api/agents" | python3 -c 'import json,sys; x=json.load(sys.stdin); print("agents:",len(x))'
curl -fsS "$BASE/api/skills" | python3 -c 'import json,sys; x=json.load(sys.stdin); print("skills:",x["total"])'
