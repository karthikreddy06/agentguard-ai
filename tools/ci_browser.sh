#!/usr/bin/env bash
set -euo pipefail
logs="$(mktemp -d)"
api_port=28000
python tools/ci_browser_server.py --port "$api_port" > "$logs/api.log" 2>&1 &
api=$!
AGENTGUARD_VITE_API_PORT="$api_port" node frontend/node_modules/vite/bin/vite.js preview frontend > "$logs/frontend.log" 2>&1 &
web=$!
trap 'kill "$api" "$web" 2>/dev/null || true; wait "$api" "$web" 2>/dev/null || true; rm -rf "$logs"' EXIT
for url in "http://127.0.0.1:$api_port/health" http://127.0.0.1:4173/health; do
  for attempt in {1..30}; do
    if curl -fsS "$url" >/dev/null 2>&1; then break; fi
    sleep 1
  done
  if ! curl -fsS "$url" >/dev/null; then
    cat "$logs/api.log" "$logs/frontend.log"
    exit 1
  fi
done
google-chrome --version
AGENTGUARD_BROWSER_URL=http://127.0.0.1:4173 npm --prefix frontend test
