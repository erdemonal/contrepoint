#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${FUSEKI_PORT:-3030}"
QUERY_FILE="${1:?query file}"
ENTITY="${2:?entity IRI}"
QUERY="$(sed "s|{{ENTITY}}|${ENTITY}|g" "$ROOT/$QUERY_FILE")"

curl -fsS -H "Accept: text/csv" \
  --data-urlencode "query=${QUERY}" \
  "http://127.0.0.1:${PORT}/contrepoint/sparql"
