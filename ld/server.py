#!/usr/bin/env python3
from __future__ import annotations

import html
import json
import os
import re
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
PAGES_BASE = os.environ.get("LD_PAGES_BASE", "https://erdemonal.github.io/contrepoint/")
ONTOLOGY_IRI = NAMESPACE + "ontology"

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

HTML_PREFIXES = (
    ("schema", "https://schema.org/"),
    ("cp", "https://w3id.org/contrepoint/"),
    ("mo", "http://purl.org/ontology/mo/"),
    ("prov", "http://www.w3.org/ns/prov#"),
    ("owl", "http://www.w3.org/2002/07/owl#"),
    ("rdf", "http://www.w3.org/1999/02/22-rdf-syntax-ns#"),
    ("rdfs", "http://www.w3.org/2000/01/rdf-schema#"),
    ("dcterms", "http://purl.org/dc/terms/"),
    ("skos", "http://www.w3.org/2004/02/skos/core#"),
    ("vann", "http://purl.org/vocab/vann/"),
    ("xsd", "http://www.w3.org/2001/XMLSchema#"),
)

LABELS: dict[str, str] = {}
LABELS_LOADED = False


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
    path = urllib.parse.unquote(parsed.path).lower()
    if "/wiki/" in path:
        return False
    extensions = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg")
    image_path = any(path.endswith(ext) or f"{ext}/" in path for ext in extensions)
    if host == "static.wikia.nocookie.net" or host.endswith(".wikia.nocookie.net"):
        return image_path
    if host == "upload.wikimedia.org":
        return path.endswith(extensions)
    if host == "i.scdn.co":
        return True
    return path.endswith(extensions)


def image_url(iri: str, relations: list[dict]) -> str | None:
    image_pred = "https://schema.org/image"
    content_pred = "https://schema.org/contentUrl"
    candidates = []
    for row in relations:
        if row["direction"]["value"] == "outgoing" and row["predicate"]["value"] == image_pred:
            candidates.append(row["object"])
    ranked = []
    for term in candidates:
        if term["type"] == "uri" and looks_like_image(term["value"]):
            url = term["value"]
            rank = 0 if "static.wikia.nocookie.net" in url else 1 if "upload.wikimedia.org" in url else 2
            ranked.append((rank, url))
    if ranked:
        ranked.sort()
        return ranked[0][1]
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
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
LABEL_PREDICATES = {
    "https://schema.org/name",
    "http://www.w3.org/2000/01/rdf-schema#label",
}
PERCENT_ESCAPE = re.compile(r"%[0-9A-Fa-f]{2}")


def label_rank(kind: str, lang: str | None) -> tuple[int, int]:
    kind_rank = 0 if kind == "name" else 1
    if lang in (None, "", "en"):
        lang_rank = 0
    elif lang == "und":
        lang_rank = 1
    else:
        lang_rank = 2
    return kind_rank, lang_rank


def load_labels() -> None:
    global LABELS_LOADED
    query = """
    PREFIX schema: <https://schema.org/>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    SELECT ?iri ?text ?kind
    WHERE {
      {
        ?iri schema:name ?text .
        BIND("name" AS ?kind)
      }
      UNION
      {
        ?iri rdfs:label ?text .
        BIND("label" AS ?kind)
      }
    }
    """
    chosen: dict[str, tuple[tuple[int, int], str]] = {}
    for row in sparql(query)["results"]["bindings"]:
        iri = row["iri"]["value"]
        text = row["text"]["value"]
        kind = row["kind"]["value"]
        rank = label_rank(kind, row["text"].get("xml:lang"))
        current = chosen.get(iri)
        if current is None or rank < current[0] or (rank == current[0] and text < current[1]):
            chosen[iri] = (rank, text)
    LABELS.clear()
    LABELS.update({iri: text for iri, (_rank, text) in chosen.items()})
    LABELS_LOADED = True


def resource_label(iri: str) -> str | None:
    if not LABELS_LOADED:
        load_labels()
    return LABELS.get(iri)


def prefixed_name(iri: str) -> str | None:
    for prefix, namespace in HTML_PREFIXES:
        if iri.startswith(namespace):
            local = iri[len(namespace) :]
            if local and "/" not in local and "#" not in local:
                return f"{prefix}:{local}"
    return None


def local_href(iri: str) -> str:
    if iri.startswith(NAMESPACE):
        if LINK_STYLE == "canonical":
            return iri
        return LOCAL_BASE + iri[len(NAMESPACE) :]
    return iri


def publication_base() -> str:
    return PAGES_BASE if LINK_STYLE == "canonical" else LOCAL_BASE


def pages_relpath(iri: str) -> str:
    rest = iri[len(NAMESPACE) :]
    parts: list[str] = []
    for segment in rest.split("/"):
        protected = segment.replace("%2F", "\0").replace("%2f", "\0")
        decoded = urllib.parse.unquote(protected).replace("\0", "%2F")
        parts.append(decoded)
    return "/".join(parts)


def quote_relpath(relpath: str) -> str:
    return "/".join(urllib.parse.quote(part, safe="") for part in relpath.split("/") if part)


def representation_href(iri: str, suffix: str) -> str:
    if not iri.startswith(NAMESPACE):
        return iri
    if LINK_STYLE == "canonical":
        return publication_base() + quote_relpath(pages_relpath(iri)) + suffix
    return LOCAL_BASE + iri[len(NAMESPACE) :] + suffix


def ontology_href() -> str:
    if LINK_STYLE == "canonical":
        return publication_base() + "ontology.html"
    return LOCAL_BASE + "ontology.html"


DOC_ROOT = ROOT / "docs"
DOC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".json": "application/json",
    ".ttl": "text/turtle; charset=utf-8",
    ".ico": "image/x-icon",
    ".icon": "image/png",
    ".ttf": "font/ttf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".map": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".wasm": "application/wasm",
}
DOC_FILES = {"/ontology.html", "/index-en.html", "/index-fr.html", "/diagram.svg", "/explorer", "/explorer/"}
DOC_PREFIXES = ("/resources/", "/sections/", "/webvowl/", "/explorer/", "/data/")


def documentation_file(path: str) -> Path | None:
    if path not in DOC_FILES and not path.startswith(DOC_PREFIXES):
        return None
    relative = "explorer/index.html" if path in {"/explorer", "/explorer/"} else path.lstrip("/")
    target = (DOC_ROOT / relative).resolve()
    root = DOC_ROOT.resolve()
    if root not in target.parents or not target.is_file():
        return None
    return target


def stylesheet_href(iri: str) -> str:
    if LINK_STYLE == "canonical":
        depth = pages_relpath(iri).count("/")
        return ("../" * depth) + "resource.css"
    return publication_base() + "resource.css"


def display_text(value: str) -> str:
    if PERCENT_ESCAPE.search(value):
        return urllib.parse.unquote(value)
    return value


def html_link(iri: str, text: str) -> str:
    href = html.escape(local_href(iri), quote=True)
    return f'<a href="{href}">{html.escape(text)}</a>'


def html_property(iri: str) -> str:
    return html_link(iri, prefixed_name(iri) or iri)


def link_text(iri: str) -> str:
    label = resource_label(iri)
    if label:
        return display_text(label)
    tail = iri.rsplit("/", 1)[-1]
    if iri.startswith(NAMESPACE) and PERCENT_ESCAPE.search(tail):
        return display_text(tail)
    return iri


SIGNATURE_PREDICATE = "https://w3id.org/contrepoint/signature"


def html_value(term: dict, predicate: str | None = None) -> str:
    if term["type"] == "uri":
        return html_link(term["value"], link_text(term["value"]))
    raw = term["value"]
    if predicate in LABEL_PREDICATES:
        raw = display_text(raw)
    if (
        predicate == SIGNATURE_PREDICATE
        and raw.startswith(("http://", "https://"))
        and looks_like_image(raw)
    ):
        href = html.escape(raw, quote=True)
        return f'<a href="{href}">{html.escape(raw)}</a>'
    text = html.escape(raw)
    lang = term.get("xml:lang")
    if lang:
        return f'{text} <small>@{html.escape(lang)}</small>'
    return text


def description_html(value: str) -> str:
    return f'<p class="description">{html.escape(value)}</p>'


def grouped_values(relations: list[dict], direction: str) -> list[tuple[str, list[str]]]:
    groups: dict[str, list[str]] = {}
    order: list[str] = []
    seen: dict[str, set[str]] = {}
    for row in relations:
        if row["direction"]["value"] != direction:
            continue
        predicate = row["predicate"]["value"]
        if direction == "outgoing" and predicate == RDF_TYPE:
            continue
        term = row["object"] if direction == "outgoing" else row["subject"]
        rendered = html_value(term, predicate)
        if predicate not in groups:
            groups[predicate] = []
            order.append(predicate)
            seen[predicate] = set()
        if rendered in seen[predicate]:
            continue
        seen[predicate].add(rendered)
        groups[predicate].append(rendered)
    return [(predicate, groups[predicate]) for predicate in order]


def type_values(classes: list[dict], relations: list[dict], iri: str) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for row in classes:
        klass = row["class"]["value"]
        if klass not in seen:
            seen.add(klass)
            values.append(html_value({"type": "uri", "value": klass}))
    for row in relations:
        if (
            row["direction"]["value"] == "outgoing"
            and row["subject"]["value"] == iri
            and row["predicate"]["value"] == RDF_TYPE
            and row["object"]["type"] == "uri"
            and row["object"]["value"] not in seen
        ):
            seen.add(row["object"]["value"])
            values.append(html_value(row["object"]))
    return values


def property_table(rows: list[tuple[str, list[str]]], value_header: str) -> str:
    body = []
    for predicate, values in rows:
        cells = "".join(f'<div class="value">{value}</div>' for value in values)
        body.append(
            "<tr>"
            f'<td class="property">{html_property(predicate)}</td>'
            f"<td>{cells}</td>"
            "</tr>"
        )
    return (
        "<table>"
        f"<thead><tr><th>Property</th><th>{html.escape(value_header)}</th></tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table>"
    )


def to_html(iri: str, classes: list[dict], relations: list[dict]) -> str:
    raw_title = (
        resource_label(iri)
        or first_literal(relations, iri, LABEL_PREDICATES)
        or iri.rsplit("/", 1)[-1]
        or iri
    )
    title = display_text(raw_title)
    description = first_literal(
        relations,
        iri,
        {"https://schema.org/description", "http://www.w3.org/2000/01/rdf-schema#comment"},
    )
    image = image_url(iri, relations)
    outgoing = []
    types = type_values(classes, relations, iri)
    if types:
        outgoing.append((RDF_TYPE, types))
    outgoing.extend(grouped_values(relations, "outgoing"))
    incoming = grouped_values(relations, "incoming")
    image_html = (
        f'<img src="{html.escape(image, quote=True)}" alt="{html.escape(title)}" referrerpolicy="no-referrer">'
        if image
        else ""
    )
    desc_html = description_html(description) if description else ""
    incoming_html = ""
    if incoming:
        incoming_html = "<h2>Incoming properties</h2>" + property_table(incoming, "Subject")
    turtle_url = html.escape(representation_href(iri, ".ttl"), quote=True)
    html_url = html.escape(representation_href(iri, ".html"), quote=True)
    ontology_url = html.escape(ontology_href(), quote=True)
    ontology_iri = html.escape(ONTOLOGY_IRI, quote=True)
    css_url = html.escape(stylesheet_href(iri), quote=True)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
  <link rel="stylesheet" href="{css_url}">
  <link rel="alternate" type="text/turtle" href="{turtle_url}">
  <link rel="describedby" href="{ontology_iri}">
</head>
<body>
  <div class="summary">
    <div class="summary-text">
      <h1>{html.escape(title)}</h1>
      <p class="iri">{html.escape(iri)}</p>
      <p class="links"><a href="{html_url}">HTML</a> · <a href="{turtle_url}">Turtle</a> · <a href="{ontology_url}">Ontology</a></p>
      {desc_html}
    </div>
    {image_html}
  </div>
  <h2>Properties</h2>
  {property_table(outgoing, "Value")}
  {incoming_html}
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
        if parsed.path == "/resource.css":
            body = (ROOT / "ld" / "resource.css").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        doc = documentation_file(parsed.path)
        if doc is not None:
            body = doc.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", DOC_TYPES.get(doc.suffix.lower(), "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        path = parsed.path
        forced = None
        if path.endswith(".ttl"):
            path = path[: -len(".ttl")]
            forced = "turtle"
        elif path.endswith(".html"):
            path = path[: -len(".html")]
            forced = "html"
        try:
            iri = resolve_iri(path, parsed.query)
        except urllib.error.URLError:
            self.send_error(503, "SPARQL endpoint unavailable")
            return
        if iri is None:
            self.send_error(404, "Unknown resource")
            return
        kind = forced or negotiate(self.headers.get("Accept"))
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
        if iri == ONTOLOGY_IRI and kind == "html":
            self.send_response(303)
            self.send_header("Location", "/ontology.html")
            self.send_header("Vary", "Accept")
            self.end_headers()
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
    load_labels()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Linked Data interface: {LOCAL_BASE}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
