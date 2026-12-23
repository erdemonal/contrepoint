#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DOCS="${1:-$ROOT/docs}"
CACHE="$ROOT/.cache/widoco"
JAR="$CACHE/widoco-1.4.26-jar-with-dependencies_JDK-17.jar"
URL="https://github.com/dgarijo/Widoco/releases/download/v1.4.26/widoco-1.4.26-jar-with-dependencies_JDK-17.jar"
SHA256="6cb1efc20c213206bb2bcf0591a8c73c16c64765acb8ad411225e619b5d77b66"
OUT="$CACHE/out"
PAGES_BASE="https://erdemonal.github.io/contrepoint/"

if [[ ! -d "$DOCS" ]]; then
  echo "Documentation folder $DOCS does not exist. Run python3 ld/generate.py first." >&2
  exit 1
fi

mkdir -p "$CACHE"
if [[ ! -f "$JAR" ]]; then
  curl -fsSL -o "$JAR" "$URL"
fi
echo "${SHA256}  ${JAR}" | sha256sum -c -

rm -rf "$OUT"
mkdir -p "$OUT"

java -jar "$JAR" \
  -ontFile "$ROOT/ontology/ontology.ttl" \
  -outFolder "$OUT" \
  -getOntologyMetadata \
  -webVowl \
  -lang en-fr \
  -rewriteAll

cp -a "$OUT"/. "$DOCS"/
cp "$ROOT/ontology/ontology.ttl" "$DOCS/ontology.ttl"

python3 - "$DOCS" "$OUT" "$PAGES_BASE" "$ROOT/ontology/ontology.ttl" <<'PY'
from pathlib import Path
import re
import sys

docs = Path(sys.argv[1])
out = Path(sys.argv[2]).resolve()
pages_base = sys.argv[3]
ontology_text = Path(sys.argv[4]).read_text(encoding="utf-8")
ontology_block = ontology_text.split("<https://w3id.org/contrepoint/ontology>", 1)[1].split("\n\n", 1)[0]
comments = {lang: text for text, lang in re.findall(r'rdfs:comment\s+"([^"]+)"@(\w+)', ontology_block)}
abstracts = {
    "en": comments.get("en", ""),
    "fr": comments.get("fr", ""),
}
needles = [
    str(out),
    str(out).replace("/", "\\"),
    str(docs.resolve()),
]

license_patterns = [
    re.compile(
        r'<dt>License:</dt><dd><a href="http://insertlicenseURIhere\.example\.org"[^>]*>.*?</a>\s*</dd>',
        re.S,
    ),
    re.compile(
        r'<dt>Licence:</dt><dd><a href="http://URIdelalicence\.example\.org"[^>]*>.*?</a>\s*</dd>',
        re.S,
    ),
]

for path in docs.rglob("*"):
    if not path.is_file():
        continue
    if path.suffix.lower() not in {".html", ".ttl", ".md", ".json", ".jsonld", ".nt", ".owl"}:
        continue
    text = path.read_text(encoding="utf-8")
    original = text
    for needle in needles:
        text = text.replace(needle, pages_base.rstrip("/"))
    text = text.replace("href=\"..\\index-en.html\"", 'href="../index-en.html"')
    text = text.replace("href=\"..\\index-fr.html\"", 'href="../index-fr.html"')
    text = text.replace("<..\\index-en.html>", "<../index-en.html>")
    text = text.replace("<..\\index-fr.html>", "<../index-fr.html>")
    if path.suffix.lower() == ".html":
        for pattern in license_patterns:
            text = pattern.sub("", text)
        text = text.replace(
            'loads.push(_ls("#introduction","sections/introduction-en.html")); \n',
            "",
        )
        text = text.replace(
            'loads.push(_ls("#introduction","sections/introduction-fr.html")); \n',
            "",
        )
        text = text.replace(
            'loads.push(_ls("#references","sections/references-en.html")); \n',
            "",
        )
        text = text.replace(
            'loads.push(_ls("#references","sections/references-fr.html")); \n',
            "",
        )
        text = text.replace('<div id="introduction"></div>\n', "")
        text = text.replace('<div id="references"></div>\n', "")
    if text != original:
        path.write_text(text, encoding="utf-8")

if abstracts["en"]:
    (docs / "sections" / "abstract-en.html").write_text(
        f'<h2>Abstract</h2><span class="markdown">\n{abstracts["en"]}</span>\n',
        encoding="utf-8",
    )
if abstracts["fr"]:
    (docs / "sections" / "abstract-fr.html").write_text(
        f'<h2>R&eacute;sum&eacute;</h2><span class="markdown">\n{abstracts["fr"]}</span>\n',
        encoding="utf-8",
    )
for name in (
    "introduction-en.html",
    "introduction-fr.html",
    "references-en.html",
    "references-fr.html",
):
    path = docs / "sections" / name
    if path.exists():
        path.unlink()

(docs / "ontology.html").write_text(
    (docs / "index-en.html").read_text(encoding="utf-8"),
    encoding="utf-8",
)
PY

test -f "$DOCS/ontology.html"
test -f "$DOCS/index-en.html"
test -f "$DOCS/webvowl/index.html"
test -f "$DOCS/webvowl/data/ontology.json"
cmp -s "$ROOT/ontology/ontology.ttl" "$DOCS/ontology.ttl"
echo "WIDOCO documentation written to $DOCS"
