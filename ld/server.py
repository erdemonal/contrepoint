#!/usr/bin/env python3
from __future__ import annotations

import html
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMESPACE = "https://w3id.org/contrepoint/"
FUSEKI = os.environ.get("FUSEKI_URL", "http://127.0.0.1:3030/contrepoint/sparql")
HOST = os.environ.get("LD_HOST", "127.0.0.1")
PORT = int(os.environ.get("LD_PORT", "8080"))
LOCAL_BASE = os.environ.get("LD_BASE", f"http://{HOST}:{PORT}/")

CLASSES_QUERY = (ROOT / "sparql" / "classes.rq").read_text()
RELATIONS_QUERY = (ROOT / "sparql" / "relations.rq").read_text()

PREFIXES = """\
@prefix cp: <https://w3id.org/contrepoint/> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix schema: <https://schema.org/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""


def sparql(query: str) -> dict:
    data = urllib.parse.urlencode({"query": query}).encode()
    req = urllib.request.Request(
        FUSEKI,
        data=data,
        headers={"Accept": "application/sparql-results+json"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())


def binding_value(row: dict, name: str) -> dict | None:
    return row.get(name)


def term_key(term: dict) -> tuple:
    return (
        term.get("type"),
        term.get("value"),
        term.get("xml:lang"),
        term.get("datatype"),
    )


def ask_exists(iri: str) -> bool:
    if any(char in iri for char in ' <>"{}|^`\\'):
        return False
    query = f"""
    ASK {{
      VALUES ?resource {{ <{iri}> }}
      {{ ?resource ?p ?o }} UNION {{ ?s ?resource ?o }} UNION {{ ?s ?p ?resource }}
    }}
    """
    try:
        return bool(sparql(query).get("boolean"))
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            return False
        raise


def iri_candidates(path: str, query: str) -> list[str]:
    raw = path.lstrip("/")
    variants = [raw, urllib.parse.unquote(raw), urllib.parse.quote(urllib.parse.unquote(raw), safe="/")]
    if query:
        variants.extend(
            [
                f"{raw}?{query}",
                f"{urllib.parse.unquote(raw)}?{urllib.parse.unquote(query)}",
            ]
        )
    seen: list[str] = []
    for item in variants:
        iri = NAMESPACE + item
        if iri not in seen and ">" not in iri and "\n" not in iri:
            seen.append(iri)
    return seen


def resolve_iri(path: str, query: str) -> str | None:
    for iri in iri_candidates(path, query):
        if ask_exists(iri):
            return iri
    return None


def load_query(template: str, iri: str) -> list[dict]:
    return sparql(template.replace("{{ENTITY}}", iri))["results"]["bindings"]


def describe(iri: str) -> tuple[list[dict], list[dict]]:
    return load_query(CLASSES_QUERY, iri), load_query(RELATIONS_QUERY, iri)


def turtle_iri(value: str) -> str:
    return f"<{value}>"


def turtle_literal(term: dict) -> str:
    value = (
        term["value"]
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )
    if term.get("xml:lang"):
        return f"\"{value}\"@{term['xml:lang']}"
    datatype = term.get("datatype")
    if datatype and datatype != "http://www.w3.org/2001/XMLSchema#string":
        return f"\"{value}\"^^<{datatype}>"
    return f"\"{value}\""


def turtle_term(term: dict) -> str:
    if term["type"] == "uri":
        return turtle_iri(term["value"])
    if term["type"] == "bnode":
        return f"_:{term['value']}"
    return turtle_literal(term)


def to_turtle(iri: str, classes: list[dict], relations: list[dict]) -> str:
    lines = [PREFIXES, f"{turtle_iri(iri)}"]
    triples: list[tuple[str, str, str]] = []
    seen: set[tuple] = set()

    def add(subj: str, pred: str, obj_turtle: str, obj_key: tuple) -> None:
        key = (subj, pred, obj_key)
        if key not in seen:
            seen.add(key)
            triples.append((subj, pred, obj_turtle))

    for row in classes:
        klass = row["class"]
        add(iri, "http://www.w3.org/1999/02/22-rdf-syntax-ns#type", turtle_term(klass), term_key(klass))

    for row in relations:
        subj = row["subject"]["value"]
        pred = row["predicate"]["value"]
        obj = row["object"]
        add(subj, pred, turtle_term(obj), term_key(obj))

    if not triples:
        return PREFIXES + f"\n{turtle_iri(iri)} .\n"

    grouped: dict[str, list[tuple[str, str]]] = {}
    for subj, pred, obj in triples:
        grouped.setdefault(subj, []).append((pred, obj))

    chunks = [PREFIXES]
    for subj, pairs in grouped.items():
        chunks.append(turtle_iri(subj))
        for i, (pred, obj) in enumerate(pairs):
            end = " ." if i == len(pairs) - 1 else " ;"
            chunks.append(f"    {turtle_iri(pred)} {obj}{end}")
        chunks.append("")
    return "\n".join(chunks)


def first_literal(relations: list[dict], iri: str, predicates: set[str]) -> str | None:
    preferred = []
    fallback = []
    for row in relations:
        if row["direction"]["value"] != "outgoing":
            continue
        if row["subject"]["value"] != iri:
            continue
        if row["predicate"]["value"] not in predicates:
            continue
        obj = row["object"]
        if obj["type"] != "literal":
            continue
        if obj.get("xml:lang") in (None, "en", "und"):
            preferred.append(obj["value"])
        else:
            fallback.append(obj["value"])
    values = preferred or fallback
    return values[0] if values else None


def looks_like_image(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.lower()
    if host == "static.wikia.nocookie.net" or host.endswith(".wikia.nocookie.net"):
        return True
    if host == "i.scdn.co" or path.startswith("/image/"):
        return True
    return path.endswith((".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg"))


def image_url(iri: str, relations: list[dict]) -> str | None:
    image_pred = "https://schema.org/image"
    content_pred = "https://schema.org/contentUrl"
    candidates = []
    for row in relations:
        if row["direction"]["value"] == "outgoing" and row["predicate"]["value"] == image_pred:
            candidates.append(row["object"])
    for term in candidates:
        if term["type"] == "uri" and looks_like_image(term["value"]):
            return term["value"]
    for term in candidates:
        if term["type"] != "uri" or not term["value"].startswith(NAMESPACE):
            continue
        rows = load_query(RELATIONS_QUERY, term["value"])
        for row in rows:
            if (
                row["direction"]["value"] == "outgoing"
                and row["predicate"]["value"] == content_pred
                and row["object"]["type"] == "uri"
                and looks_like_image(row["object"]["value"])
            ):
                return row["object"]["value"]
    if iri.startswith(NAMESPACE + "id/image/"):
        for row in relations:
            if (
                row["direction"]["value"] == "outgoing"
                and row["subject"]["value"] == iri
                and row["predicate"]["value"] == content_pred
                and row["object"]["type"] == "uri"
            ):
                return row["object"]["value"]
    return None


LINK_STYLE = os.environ.get("LD_LINK_STYLE", "local")


def local_href(iri: str) -> str:
    if iri.startswith(NAMESPACE):
        if LINK_STYLE == "canonical":
            return iri
        return LOCAL_BASE + iri[len(NAMESPACE) :]
    return iri


def html_value(term: dict) -> str:
    if term["type"] == "uri":
        href = html.escape(local_href(term["value"]), quote=True)
        label = html.escape(term["value"])
        return f'<a href="{href}">{label}</a>'
    text = html.escape(term["value"])
    lang = term.get("xml:lang")
    if lang:
        return f'{text} <small>@{html.escape(lang)}</small>'
    return text


def short_text(value: str, limit: int = 500) -> str:
    value = " ".join(value.split())
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def to_html(iri: str, classes: list[dict], relations: list[dict]) -> str:
    title = (
        first_literal(relations, iri, {"https://schema.org/name", "http://www.w3.org/2000/01/rdf-schema#label"})
        or iri.rsplit("/", 1)[-1]
        or iri
    )
    description = first_literal(
        relations,
        iri,
        {"https://schema.org/description", "http://www.w3.org/2000/01/rdf-schema#comment"},
    )
    image = image_url(iri, relations)
    rows = []
    for row in classes:
        klass = row["class"]["value"]
        rows.append(
            "<tr><td>type</td><td>rdf:type</td>"
            f"<td>{html_value({'type': 'uri', 'value': klass})}</td></tr>"
        )
    for row in relations:
        rows.append(
            "<tr>"
            f"<td>{html.escape(row['direction']['value'])}</td>"
            f"<td>{html_value(row['predicate'])}</td>"
            f"<td>{html_value(row['object'] if row['direction']['value']=='outgoing' else row['subject'])}</td>"
            "</tr>"
        )
    image_html = (
        f'<p><img src="{html.escape(image, quote=True)}" alt="{html.escape(title)}" referrerpolicy="no-referrer" style="max-width:240px"></p>'
        if image
        else ""
    )
    desc_html = f"<p>{html.escape(short_text(description))}</p>" if description else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
</head>
<body>
  <h1>{html.escape(title)}</h1>
  <p><code>{html.escape(iri)}</code></p>
  {desc_html}
  {image_html}
  <table border="1" cellpadding="4" cellspacing="0">
    <thead><tr><th>Direction</th><th>Relation</th><th>Value</th></tr></thead>
    <tbody>
      {''.join(rows)}
    </tbody>
  </table>
</body>
</html>
"""


def parse_accept(accept: str) -> list[tuple[str, float]]:
    items: list[tuple[str, float]] = []
    for part in accept.split(","):
        item = part.strip()
        if not item:
            continue
        pieces = [p.strip() for p in item.split(";")]
        mime = pieces[0].lower()
        q = 1.0
        for param in pieces[1:]:
            if param.lower().startswith("q="):
                try:
                    q = float(param[2:])
                except ValueError:
                    q = 0.0
        items.append((mime, q))
    return items


def match_quality(items: list[tuple[str, float]], concrete: str) -> float | None:
    type_, _subtype = concrete.split("/", 1)
    best_spec = -1
    best_q: float | None = None
    for mime, q in items:
        if mime == concrete:
            spec = 3
        elif mime == f"{type_}/*":
            spec = 2
        elif mime == "*/*":
            spec = 1
        else:
            continue
        if spec > best_spec:
            best_spec = spec
            best_q = q
        elif spec == best_spec and best_q is not None:
            best_q = max(best_q, q)
    return best_q


def negotiate(accept: str | None) -> str | None:
    if not accept or not accept.strip():
        return "html"
    items = parse_accept(accept)
    html_scores = [
        match_quality(items, "text/html"),
        match_quality(items, "application/xhtml+xml"),
    ]
    turtle_scores = [
        match_quality(items, "text/turtle"),
        match_quality(items, "application/x-turtle"),
        match_quality(items, "application/turtle"),
    ]
    html_q = max((q for q in html_scores if q is not None), default=0.0)
    turtle_q = max((q for q in turtle_scores if q is not None), default=0.0)
    if html_q <= 0 and turtle_q <= 0:
        return None
    if turtle_q > html_q:
        return "turtle"
    return "html"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", ""):
            self.send_response(303)
            self.send_header("Location", "/ontology")
            self.end_headers()
            return
        try:
            iri = resolve_iri(parsed.path, parsed.query)
        except urllib.error.URLError:
            self.send_error(503, "SPARQL endpoint unavailable")
            return
        if iri is None:
            self.send_error(404, "Unknown resource")
            return
        kind = negotiate(self.headers.get("Accept"))
        if kind is None:
            self.send_response(406)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Vary", "Accept")
            body = b"Accept text/turtle or text/html\n"
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        classes, relations = describe(iri)
        if kind == "turtle":
            body = to_turtle(iri, classes, relations).encode()
            content_type = "text/turtle; charset=utf-8"
        else:
            body = to_html(iri, classes, relations).encode()
            content_type = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Vary", "Accept")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self) -> None:
        self.do_GET()


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Linked Data interface: {LOCAL_BASE}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
