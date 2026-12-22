#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CACHE="$ROOT/.cache"
FUSEKI_VERSION="6.4.0"
FUSEKI_SHA512="ffa1b2253e956f31f08af0dbd5f1f714b50dd4d1a44a2c8a15f559af74e6eefa76c2a338e95d9ca6f4e915db34838eea6ac6d586ddf5f4ee45b6eb5ade38d2ea"
FUSEKI_TGZ="$CACHE/fuseki/apache-jena-fuseki-${FUSEKI_VERSION}.tar.gz"
FUSEKI_HOME="$CACHE/fuseki/apache-jena-fuseki-${FUSEKI_VERSION}"
SCHEMA="$CACHE/schemaorg/schemaorg-current-https.ttl"
CONFIG="$CACHE/fuseki-config.ttl"
BASE="$CACHE/fuseki-base"
PORT="${FUSEKI_PORT:-3030}"
PIDFILE="$CACHE/fuseki.pid"

mkdir -p "$CACHE/fuseki" "$CACHE/schemaorg" "$BASE"

if [[ ! -f "$FUSEKI_TGZ" ]]; then
  curl -fL --retry 3 -o "$FUSEKI_TGZ" \
    "https://downloads.apache.org/jena/binaries/apache-jena-fuseki-${FUSEKI_VERSION}.tar.gz"
fi
echo "${FUSEKI_SHA512}  ${FUSEKI_TGZ}" | sha512sum -c -
if [[ ! -x "$FUSEKI_HOME/fuseki-server" ]]; then
  tar -xzf "$FUSEKI_TGZ" -C "$CACHE/fuseki"
fi

if [[ ! -f "$SCHEMA" ]]; then
  curl -fL --retry 3 -o "$SCHEMA" \
    "https://schema.org/version/latest/schemaorg-current-https.ttl"
fi

cat > "$CONFIG" <<EOF
PREFIX fuseki: <http://jena.apache.org/fuseki#>
PREFIX rdf:    <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX ja:     <http://jena.hpl.hp.com/2005/11/Assembler#>

<#service> rdf:type fuseki:Service ;
    fuseki:name "contrepoint" ;
    fuseki:endpoint [ fuseki:operation fuseki:query ; fuseki:name "sparql" ] ;
    fuseki:endpoint [ fuseki:operation fuseki:query ] ;
    fuseki:dataset <#dataset> .

<#dataset> rdf:type ja:RDFDataset ;
    ja:defaultGraph <#baseModel> .

<#baseModel> rdf:type ja:MemoryModel ;
    ja:content [ ja:externalContent <file:${ROOT}/data/rdf/contrepoint.ttl> ] ;
    ja:content [ ja:externalContent <file:${ROOT}/ontology/ontology.ttl> ] ;
    ja:content [ ja:externalContent <file:${SCHEMA}> ] .
EOF

if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "Fuseki already running on port ${PORT} (pid $(cat "$PIDFILE"))"
  exit 0
fi

export FUSEKI_HOME FUSEKI_BASE="$BASE"
nohup "$FUSEKI_HOME/fuseki-server" --port "$PORT" --config "$CONFIG" \
  > "$CACHE/fuseki.log" 2>&1 &
echo $! > "$PIDFILE"

for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:${PORT}/$/ping" >/dev/null 2>&1; then
    echo "Fuseki SPARQL endpoint: http://127.0.0.1:${PORT}/contrepoint/sparql"
    exit 0
  fi
  sleep 1
done

echo "Fuseki failed to start. See $CACHE/fuseki.log" >&2
exit 1
