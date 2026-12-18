from __future__ import annotations

import re
from urllib.parse import quote

PREFIXES = {
    "cp": "https://w3id.org/contrepoint/",
    "schema": "https://schema.org/",
    "mo": "http://purl.org/ontology/mo/",
    "prov": "http://www.w3.org/ns/prov#",
    "owl": "http://www.w3.org/2002/07/owl#",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
}


def iri(value: str) -> str:
    cleaned = "".join(ch if ch not in '<>"{}|^`\\ \n\r\t' else quote(ch, safe="") for ch in value)
    return f"<{cleaned}>"


def literal(value: str, lang: str | None = None, datatype: str | None = None) -> str:
    text = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    token = f'"{text}"'
    if lang:
        return token + "@" + lang
    if datatype:
        return token + "^^" + compact(datatype)
    return token


def compact(value: str) -> str:
    if value.startswith(('"', "_:")):
        return value
    for prefix, namespace in PREFIXES.items():
        if value.startswith(namespace):
            local_name = value[len(namespace) :]
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", local_name):
                return prefix + ":" + local_name
            break
    return iri(value)


class Graph:
    def __init__(self) -> None:
        self.triples: set[tuple[str, str, str]] = set()

    def add(self, subject: str | None, predicate: str | None, obj: str | None) -> None:
        if not subject or not predicate or obj is None or obj == "":
            return
        self.triples.add((subject, predicate, obj))

    def write(self, path: str) -> None:
        lines = [f"@prefix {name}: <{namespace}> ." for name, namespace in PREFIXES.items()]
        lines.append("")
        grouped: dict[str, list[tuple[str, str]]] = {}
        for subject, predicate, obj in sorted(self.triples):
            grouped.setdefault(subject, []).append((predicate, obj))
        for subject, pairs in grouped.items():
            body = " ;\n    ".join(f"{compact(predicate)} {compact(obj)}" for predicate, obj in pairs)
            lines.append(f"{compact(subject)} {body} .")
            lines.append("")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
