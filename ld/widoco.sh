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
if [[ ! -f "$ROOT/ontology/diagram.svg" || ! -f "$ROOT/ld/widoco.css" ]]; then
  echo "Missing ontology/diagram.svg or ld/widoco.css" >&2
  exit 1
fi

mkdir -p "$CACHE"
if [[ ! -f "$JAR" ]]; then
  curl -fsSL -o "$JAR" "$URL"
fi
echo "${SHA256}  ${JAR}" | sha256sum -c -

rm -rf "$OUT"
mkdir -p "$OUT"

# OWLAPI, used by WIDOCO, treats an undeclared range IRI as a datatype.
# schema:Organization is the only reused range that this ontology does not
# otherwise introduce as a class, so the four object properties that use it
# were emitted as both object and datatype properties. Declare it only in the
# documentation input; the published ontology and its modelling axioms stay unchanged.
DOC_ONT="$CACHE/ontology-widoco.ttl"
python3 - "$ROOT/ontology/ontology.ttl" "$DOC_ONT" <<'PY'
from pathlib import Path
import sys
src = Path(sys.argv[1]).read_text(encoding="utf-8")
Path(sys.argv[2]).write_text(
    src.rstrip() + "\n\nschema:Organization a owl:Class .\n",
    encoding="utf-8",
)
PY

java -jar "$JAR" \
  -ontFile "$DOC_ONT" \
  -outFolder "$OUT" \
  -getOntologyMetadata \
  -webVowl \
  -lang en-fr \
  -rewriteAll

SRC="$OUT"
if [[ -f "$OUT/doc/index-en.html" ]]; then
  SRC="$OUT/doc"
fi
cp -a "$SRC"/. "$DOCS"/
rm -rf "$DOCS/doc"
cp "$ROOT/ontology/ontology.ttl" "$DOCS/ontology.ttl"
cp "$ROOT/ontology/diagram.svg" "$DOCS/diagram.svg"
cp "$ROOT/ld/widoco.css" "$DOCS/resources/widoco.css"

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
        if 'href="resources/widoco.css"' not in text and 'resources/slider.css' in text:
            text = text.replace(
                '<link rel="stylesheet" href="resources/slider.css" media="screen"/>',
                '<link rel="stylesheet" href="resources/slider.css" media="screen"/>\n<link rel="stylesheet" href="resources/widoco.css" media="screen"/>',
            )
        text = text.replace("Ontology Specification Draft", "Contrepoint Ontology Specification")
        text = text.replace('<h3 id="ns" class="list">', '<h3 id="ns-heading" class="list">')
        text = text.replace(
            '<h3 id="namedindividuals" class="list">',
            '<h3 id="namedindividuals-heading" class="list">',
        )
        text = text.replace(
            '<dd><a href="https://w3id.org/contrepoint/">https://w3id.org/contrepoint/</a></dd>',
            '<dd><a href="https://w3id.org/contrepoint/ontology">https://w3id.org/contrepoint/ontology</a></dd>',
        )
        text = text.replace(
            '"url":"https://w3id.org/contrepoint/"',
            '"url":"https://w3id.org/contrepoint/ontology"',
        )
        text = text.replace(
            "Document describing the ontology https://w3id.org/contrepoint/",
            "Document describing the ontology https://w3id.org/contrepoint/ontology",
        )
        text = text.replace(
            'webvowl/#iri=https://w3id.org/contrepoint/"',
            'webvowl/#iri=https://w3id.org/contrepoint/ontology"',
        )
        text = text.replace(
            '<img src="https://img.shields.io/badge/License-https://creativecommons.org/licenses/by/4.0/-blue.svg" alt="https://creativecommons.org/licenses/by/4.0/" />',
            "CC BY 4.0",
        )
        citation = (
            'Dawood Fayad, Erdem Önal. Contrepoint Ontology. 2026. '
            '<a href="https://w3id.org/contrepoint/ontology">https://w3id.org/contrepoint/ontology</a>'
        )
        text = text.replace("<dd>Dawood Fayad, Erdem Önal.</dd>", f"<dd>{citation}</dd>")
        text = text.replace(
            "<dd>Dawood Fayad, Erdem Önal. Contrepoint Ontology. 2026. https://w3id.org/contrepoint/ontology</dd>",
            f"<dd>{citation}</dd>",
        )
        if path.name in {"index-en.html", "ontology.html"} and "Mines Saint-Étienne" not in text:
            text = text.replace(
                "the program used to create the template used in this documentation.</p>",
                "the program used to create the template used in this documentation.</p>\n"
                "<p>The authors also thank <a href=\"https://www.emse.fr/~zimmermann/CV/\">Antoine Zimmermann</a> and <a href=\"https://www.vcharpenay.fr/\">Victor Charpenay</a> for teaching the <a href=\"https://www.emse.fr/~zimmermann/Teaching/SemWeb/\">Semantic Web</a> course at Mines Saint-Étienne.</p>",
            )
        if path.name == "index-fr.html" and "Mines Saint-Étienne" not in text:
            text = text.replace(
                "le programme utilis&eacute; pour cr&eacute;er le template de cette documentation.</p>",
                "le programme utilis&eacute; pour cr&eacute;er le template de cette documentation.</p>\n"
                "<p>Les auteurs remercient &eacute;galement <a href=\"https://www.emse.fr/~zimmermann/CV/\">Antoine Zimmermann</a> et <a href=\"https://www.vcharpenay.fr/\">Victor Charpenay</a> pour avoir enseign&eacute; le cours du <a href=\"https://www.emse.fr/~zimmermann/Teaching/SemWeb/\">Web s&eacute;mantique</a> &agrave; Mines Saint-&Eacute;tienne.</p>",
            )
    if text != original:
        path.write_text(text, encoding="utf-8")

diagrams = {
    "en": (
        '<figure class="ontology-diagram">\n'
        '<a class="ontology-diagram-image" href="diagram.svg" target="_blank" rel="noopener">'
        '<img src="diagram.svg" alt="Contrepoint ontology diagram"/></a>\n'
        '<figcaption>The diagram shows the relationships between artists, compositions, '
        'recordings and releases, as well as the four classes defined in Contrepoint.</figcaption>\n'
        '<p><a href="diagram.svg" target="_blank" rel="noopener">Open full size</a></p>\n'
        "</figure>\n"
    ),
    "fr": (
        '<figure class="ontology-diagram">\n'
        '<a class="ontology-diagram-image" href="diagram.svg" target="_blank" rel="noopener">'
        '<img src="diagram.svg" alt="Diagramme de l\'ontologie Contrepoint"/></a>\n'
        '<figcaption>Le diagramme présente les relations entre les artistes, les compositions, '
        'les enregistrements et les éditions musicales, ainsi que les quatre classes définies '
        'dans Contrepoint.</figcaption>\n'
        '<p><a href="diagram.svg" target="_blank" rel="noopener">Ouvrir en taille r&eacute;elle</a></p>\n'
        "</figure>\n"
    ),
}
for lang, figure in diagrams.items():
    overview = docs / "sections" / f"overview-{lang}.html"
    text = overview.read_text(encoding="utf-8")
    if 'class="ontology-diagram"' not in text:
        marker = "<h4>"
        if marker not in text:
            raise SystemExit(f"Overview section {overview} has no insertion point")
        overview.write_text(text.replace(marker, figure + marker, 1), encoding="utf-8")

explore = {
    "en": (
        "<h3>Explore the knowledge graph</h3>\n"
        "<p>"
        '<a href="https://w3id.org/contrepoint/id/person/shaniapedia/161">Shania Twain</a> · '
        '<a href="https://w3id.org/contrepoint/id/group/blackpink/96">BLACKPINK</a> · '
        '<a href="https://w3id.org/contrepoint/id/person/aya_nakamura/145">Aya Nakamura</a> · '
        '<a href="https://w3id.org/contrepoint/explorer">SPARQL Explorer</a>'
        "</p>\n"
    ),
    "fr": (
        "<h3>Explorer le graphe de connaissances</h3>\n"
        "<p>"
        '<a href="https://w3id.org/contrepoint/id/person/shaniapedia/161">Shania Twain</a> · '
        '<a href="https://w3id.org/contrepoint/id/group/blackpink/96">BLACKPINK</a> · '
        '<a href="https://w3id.org/contrepoint/id/person/aya_nakamura/145">Aya Nakamura</a> · '
        '<a href="https://w3id.org/contrepoint/explorer">explorateur SPARQL</a>'
        "</p>\n"
    ),
}
for lang, block in explore.items():
    overview = docs / "sections" / f"overview-{lang}.html"
    text = overview.read_text(encoding="utf-8")
    if "Explore the knowledge graph" not in text and "Explorer le graphe de connaissances" not in text:
        marker = '<figure class="ontology-diagram">'
        if marker not in text:
            raise SystemExit(f"Overview section {overview} has no diagram")
        overview.write_text(text.replace(marker, block + marker, 1), encoding="utf-8")

introductions = {
    "en": (
        "This ontology has the following classes and properties.",
        "Contrepoint reuses Schema.org classes for artists, compositions, "
        "recordings and releases. The classes and properties listed below "
        "are defined in the Contrepoint namespace.",
    ),
    "fr": (
        "Cette ontologie a les classes et propri&eacute;t&eacute;s suivantes.",
        "Contrepoint réutilise les classes de Schema.org pour les artistes, "
        "les compositions, les enregistrements et les éditions musicales. "
        "Les classes et propriétés présentées ci-dessous sont définies "
        "dans l’espace de noms de Contrepoint.",
    ),
}
for lang, (default, introduction) in introductions.items():
    overview = docs / "sections" / f"overview-{lang}.html"
    text = overview.read_text(encoding="utf-8")
    if default not in text:
        raise SystemExit(f"Overview section {overview} has no default introduction")
    overview.write_text(text.replace(default, introduction, 1), encoding="utf-8")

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

descriptions = {
    "en": (
        "Contrepoint reuses Schema.org to describe artists, musical compositions, "
        "recordings, albums and releases. It defines additional classes and properties "
        "for lyrics, fan pairings, fandom names and recording periods.",
        "The knowledge graph uses the Music Ontology for artist origins and release "
        "metadata, and PROV-O to identify data sources.",
    ),
    "fr": (
        "Contrepoint réutilise Schema.org pour décrire les artistes, les compositions "
        "musicales, les enregistrements, les albums et les éditions musicales. Elle définit "
        "des classes et des propriétés supplémentaires pour les paroles, les appariements "
        "de fans, les noms de fandom et les périodes d’enregistrement.",
        "Le graphe de connaissances utilise Music Ontology pour l’origine des artistes "
        "et les métadonnées des éditions musicales, ainsi que PROV-O pour identifier "
        "les sources des données.",
    ),
}
for lang, paragraphs in descriptions.items():
    description = docs / "sections" / f"description-{lang}.html"
    heading, end, _ = description.read_text(encoding="utf-8").partition("</h2>")
    if not end:
        raise SystemExit(f"Description section {description} has no heading")
    body = "\n".join(f"<p>{paragraph}</p>" for paragraph in paragraphs)
    description.write_text(f"{heading}{end}\n\n{body}\n", encoding="utf-8")
for name in (
    "introduction-en.html",
    "introduction-fr.html",
    "references-en.html",
    "references-fr.html",
):
    path = docs / "sections" / name
    if path.exists():
        path.unlink()

for name in ("index-en.html", "index-fr.html"):
    page = docs / name
    text = page.read_text(encoding="utf-8")
    for extension in ("ttl", "jsonld", "owl", "nt"):
        relative = f'href="ontology.{extension}"'
        if relative not in text:
            raise SystemExit(f"Documentation page {page} has no ontology.{extension} link")
        text = text.replace(relative, f'href="https://w3id.org/contrepoint/ontology.{extension}"')
    page.write_text(text, encoding="utf-8")

(docs / "ontology.html").write_text(
    (docs / "index-en.html").read_text(encoding="utf-8"),
    encoding="utf-8",
)

import json

authors = dict(
    re.findall(
        r'<(https://orcid\.org/[^>]+)>\s+a schema:Person ;\s+schema:name "([^"]+)"',
        ontology_text,
    )
)
vowl_path = docs / "webvowl" / "data" / "ontology.json"
vowl = json.loads(vowl_path.read_text(encoding="utf-8"))
header = vowl.setdefault("header", {})
if "labels" in header:
    header["title"] = header["labels"]
if "comments" in header:
    header["description"] = header["comments"]
if isinstance(header.get("author"), list):
    header["author"] = [authors.get(author, author) for author in header["author"]]
for entries in (header.get("other") or {}).values():
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, dict) and entry.get("value") in authors:
                entry["value"] = authors[entry["value"]]
                entry["type"] = "label"
for cls in vowl.get("class", []):
    for individual in cls.get("individuals", []) or []:
        iri = individual.get("iri")
        if iri in authors:
            labels = individual.setdefault("labels", {})
            labels["en"] = authors[iri]
            labels["fr"] = authors[iri]
            labels["undefined"] = authors[iri]
vowl_path.write_text(json.dumps(vowl, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY

python3 "$ROOT/ld/serialize_ontology.py" "$ROOT/ontology/ontology.ttl" "$DOCS"

test -f "$DOCS/ontology.html"
test -f "$DOCS/index-en.html"
test -f "$DOCS/webvowl/index.html"
test -f "$DOCS/webvowl/data/ontology.json"
test -f "$DOCS/diagram.svg"
test -f "$DOCS/ontology.owl"
test -f "$DOCS/ontology.jsonld"
test -f "$DOCS/ontology.nt"
test -f "$DOCS/resources/widoco.css"
cmp -s "$ROOT/ontology/ontology.ttl" "$DOCS/ontology.ttl"
cmp -s "$ROOT/ontology/diagram.svg" "$DOCS/diagram.svg"
echo "WIDOCO documentation written to $DOCS"
