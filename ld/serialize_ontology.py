#!/usr/bin/env python3
"""Write downloadable ontology serializations from ontology/ontology.ttl."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from rdflib import Graph
from rdflib.compare import isomorphic

SERIALIZATIONS = (
    ("ontology.ttl", "turtle"),
    ("ontology.owl", "xml"),
    ("ontology.jsonld", "json-ld"),
    ("ontology.nt", "nt"),
)


def load_graph(path: Path, rdf_format: str) -> Graph:
    graph = Graph()
    graph.parse(path, format=rdf_format)
    return graph


def main() -> None:
    source = Path(sys.argv[1])
    docs = Path(sys.argv[2])
    shutil.copyfile(source, docs / "ontology.ttl")

    ontology = load_graph(source, "turtle")
    ontology.serialize(destination=docs / "ontology.owl", format="xml")
    ontology.serialize(destination=docs / "ontology.jsonld", format="json-ld")
    ontology.serialize(destination=docs / "ontology.nt", format="nt")

    for name, rdf_format in SERIALIZATIONS:
        published = load_graph(docs / name, rdf_format)
        if len(published) != len(ontology) or not isomorphic(ontology, published):
            raise SystemExit(f"{docs / name} is not isomorphic to {source}")

    print(f"Published ontology serializations match {source} ({len(ontology)} triples)")


if __name__ == "__main__":
    main()
