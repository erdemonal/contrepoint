#!/usr/bin/env python3
from __future__ import annotations

import argparse
import concurrent.futures
import json
import shutil
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ld"))

import server  # noqa: E402

OUT = ROOT / "docs"
PAGES_BASE = "https://erdemonal.github.io/contrepoint/"


def local_iris() -> list[str]:
    query = """
    SELECT DISTINCT ?iri
    WHERE {
      { ?iri ?p ?o } UNION { ?s ?iri ?o } UNION { ?s ?p ?iri }
      FILTER(isIRI(?iri) && STRSTARTS(STR(?iri), "https://w3id.org/contrepoint/"))
    }
    ORDER BY ?iri
    """
    rows = server.sparql(query)["results"]["bindings"]
    return [row["iri"]["value"] for row in rows]


def pages_relpath(iri: str, decode_slash: bool = False) -> Path:
    rest = iri[len(server.NAMESPACE) :]
    parts: list[str] = []
    for segment in rest.split("/"):
        if decode_slash:
            decoded = urllib.parse.unquote(segment)
            nested = [piece for piece in decoded.split("/") if piece]
            if not nested or any(piece in (".", "..") for piece in nested):
                raise ValueError(f"Unsafe path segment in {iri}")
            parts.extend(nested)
            continue
        protected = segment.replace("%2F", "\0").replace("%2f", "\0")
        decoded = urllib.parse.unquote(protected).replace("\0", "%2F")
        if decoded in ("", ".", ".."):
            raise ValueError(f"Unsafe path segment in {iri}")
        parts.append(decoded)
    return Path(*parts)


def write_resource(iri: str) -> tuple[str, Path, Path]:
    classes, relations = server.describe(iri)
    rel = pages_relpath(iri)
    html_path = OUT / f"{rel}.html"
    ttl_path = OUT / f"{rel}.ttl"
    html_path.parent.mkdir(parents=True, exist_ok=True)
    html = server.to_html(iri, classes, relations)
    turtle = server.to_turtle(iri, classes, relations)
    html_path.write_text(html, encoding="utf-8")
    ttl_path.write_text(turtle, encoding="utf-8")
    if "%2F" in iri or "%2f" in iri:
        decoded_rel = pages_relpath(iri, decode_slash=True)
        decoded_html = OUT / f"{decoded_rel}.html"
        decoded_ttl = OUT / f"{decoded_rel}.ttl"
        decoded_html.parent.mkdir(parents=True, exist_ok=True)
        decoded_html.write_text(html, encoding="utf-8")
        decoded_ttl.write_text(turtle, encoding="utf-8")
    return iri, html_path, ttl_path


def write_index() -> None:
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    (OUT / "index.html").write_text(
        """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta http-equiv="refresh" content="0; url=ontology.html">
  <title>Contrepoint</title>
</head>
<body>
  <p><a href="https://w3id.org/contrepoint/ontology">Contrepoint ontology</a></p>
</body>
</html>
""",
        encoding="utf-8",
    )


def main() -> None:
    global OUT
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out
    server.LINK_STYLE = "canonical"
    server.load_labels()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    shutil.copyfile(ROOT / "ld" / "resource.css", OUT / "resource.css")
    data_dir = OUT / "data"
    data_dir.mkdir()
    shutil.copyfile(ROOT / "data" / "rdf" / "contrepoint.ttl", data_dir / "contrepoint.ttl")
    shutil.copyfile(ROOT / "ontology" / "ontology.ttl", data_dir / "ontology.ttl")
    schema = ROOT / ".cache" / "schemaorg" / "schemaorg-current-https.ttl"
    if not schema.is_file():
        raise SystemExit("schema.org vocabulary is missing; run bash sparql/start.sh first")
    shutil.copyfile(schema, data_dir / "schemaorg.ttl")
    shutil.copytree(ROOT / "ld" / "explorer", OUT / "explorer")
    iris = local_iris()
    failures: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(write_resource, iri) for iri in iris]
        for i, future in enumerate(concurrent.futures.as_completed(futures), 1):
            try:
                future.result()
            except Exception as exc:  # noqa: BLE001
                failures.append(str(exc))
            if i % 500 == 0 or i == len(iris):
                print(f"generated {i}/{len(iris)}", flush=True)
    write_index()
    html_files = [path for path in OUT.rglob("*.html") if path.name != "index.html"]
    ttl_files = list(OUT.rglob("*.ttl"))
    manifest = {
        "resources": len(iris),
        "html": len(html_files),
        "turtle": len(ttl_files),
        "failures": failures,
        "pages_base": PAGES_BASE,
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    if failures or manifest["html"] < len(iris) or manifest["turtle"] < len(iris):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
