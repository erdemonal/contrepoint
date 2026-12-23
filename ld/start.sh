#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${LD_PORT:-8080}"
PIDFILE="$ROOT/.cache/ld.pid"

bash "$ROOT/sparql/start.sh"

if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "Linked Data interface already running on port ${PORT} (pid $(cat "$PIDFILE"))"
  exit 0
fi

nohup python3 "$ROOT/ld/server.py" > "$ROOT/.cache/ld.log" 2>&1 &
echo $! > "$PIDFILE"

for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${PORT}/ontology" >/dev/null 2>&1; then
    echo "Linked Data interface: http://127.0.0.1:${PORT}/"
    exit 0
  fi
  sleep 0.2
done

echo "Linked Data interface failed to start. See $ROOT/.cache/ld.log" >&2
exit 1
