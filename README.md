# Contrepoint

A Knowledge Graph built from different music wikis, inspired by how DBpedia/YAGO are built from Wikipedia.

## Architecture

![Contrepoint system architecture](ontology/SystemArchitecture.svg)

## Sources

- [Shaniapedia](https://shania-twain.fandom.com/)
- [BLACKPINK Wiki](https://blackpink.fandom.com/)
- [Aya Nakamura Wiki](https://ayanakamura.fandom.com/)
- [MusicBrainz](https://musicbrainz.org/)

## SPARQL

```bash
bash sparql/start.sh
```

Endpoint: `http://127.0.0.1:3030/contrepoint/sparql`

## Linked Data

- [Shania Twain](https://erdemonal.github.io/contrepoint/id/person/shaniapedia/161.html)
- [BLACKPINK](https://erdemonal.github.io/contrepoint/id/group/blackpink/96.html)
- [Aya Nakamura](https://erdemonal.github.io/contrepoint/id/person/aya_nakamura/145.html)
- [SPARQL Explorer](https://erdemonal.github.io/contrepoint/explorer/)
