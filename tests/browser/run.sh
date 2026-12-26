#!/bin/sh
set -eu
python3 tests/browser/server.py &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
for i in $(seq 1 60); do
  kill -0 "$pid" || exit 1
  if curl -fs http://127.0.0.1:8127/api/health >/dev/null; then break; fi
  sleep .25
done
kill -0 "$pid"
node tests/browser/workflows.cjs
