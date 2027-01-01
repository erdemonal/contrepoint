# Contrepoint

[![Publish Linked Data](https://github.com/erdemonal/contrepoint/actions/workflows/pages.yml/badge.svg)](https://github.com/erdemonal/contrepoint/actions/workflows/pages.yml)

Contrepoint is a music knowledge graph built from [Shaniapedia](https://shania-twain.fandom.com/), the [BLACKPINK Wiki](https://blackpink.fandom.com/), and the [Aya Nakamura Wiki](https://ayanakamura.fandom.com/). It links artists, albums, and recordings to [MusicBrainz](https://musicbrainz.org/) and preserves the track order of individual releases. Its name refers to counterpoint, a musical technique combining independent melodic lines into a coherent whole.

[Ontology](https://w3id.org/contrepoint/ontology) · [SPARQL Explorer](https://w3id.org/contrepoint/explorer) · [Knowledge graph in Turtle](https://w3id.org/contrepoint/data/contrepoint.ttl)

Browse the entries for [Shania Twain](https://w3id.org/contrepoint/id/person/shaniapedia/161), [BLACKPINK](https://w3id.org/contrepoint/id/group/blackpink/96), and [Aya Nakamura](https://w3id.org/contrepoint/id/person/aya_nakamura/145).

The ontology is available in [Turtle](https://w3id.org/contrepoint/ontology.ttl), [RDF/XML](https://w3id.org/contrepoint/ontology.owl), [JSON-LD](https://w3id.org/contrepoint/ontology.jsonld), and [N-Triples](https://w3id.org/contrepoint/ontology.nt).

## Architecture

![Contrepoint system architecture](ontology/SystemArchitecture.svg)

Contrepoint extracts wiki pages with the MediaWiki API, matches their entities to MusicBrainz, and maps both sources to the Contrepoint ontology. The resulting `contrepoint.ttl` is validated with SHACL.

Apache Jena Fuseki loads the knowledge graph, the Contrepoint ontology, and the Schema.org vocabulary. The local Linked Data server queries Fuseki to generate HTML or Turtle descriptions of individual resources.

GitHub Pages serves static files. During deployment, Fuseki runs the queries needed to generate an HTML file and a Turtle file for each resource. The SPARQL Explorer loads the same data as Fuseki into Oxigraph and runs queries in the browser. WIDOCO produces the ontology documentation, and W3ID provides persistent IRIs.

## Wiki extraction

The [extraction scripts](extract/) use mwclient to access the MediaWiki API, sending a User-Agent and waiting between requests to avoid overloading the wikis.

The extraction covers the content namespaces of each wiki. User and discussion pages are excluded. The `query` action lists the pages in these namespaces with `list=allpages`, following the `continue` parameter. For each page, the `parse` action retrieves the wikitext, templates, links, and images. The `query` action also provides interlanguage links, external links, template definitions, and image metadata.

The snapshot holds 197 non-redirect pages from Shaniapedia, 443 from the BLACKPINK Wiki, and 67 from the Aya Nakamura Wiki. The 62 redirect pages are kept so that their titles can serve as alternative names of the target entities. The [raw data](data/raw/) is kept in the repository so the graph can be rebuilt from the same sources.

## Ontology and data model

The [Contrepoint ontology](ontology/ontology.ttl) was built from the infobox templates of the three wikis and the data available in MusicBrainz. Infobox fields with the same meaning across wikis share one term. Schema.org is the main vocabulary. Fandom's JSON-LD describes only web pages and omits infobox content. MusicBrainz publishes JSON-LD based on Schema.org. Contrepoint follows the MusicBrainz JSON-LD mapping for albums and releases. A release group corresponds to `schema:MusicAlbum` and an individual release to `schema:MusicRelease`. The data itself comes from the MusicBrainz JSON API.

Where Schema.org has no suitable term, Contrepoint reuses other vocabularies. The Music Ontology covers an artist's origin and a release's status, barcode, and country of publication. PROV-O links entities to their source through `prov:wasDerivedFrom`. The BLACKPINK Wiki also contains pages about the members' pets. Contrepoint defines `cp:Animal` and `cp:animalBirthDate` to describe them. Schema.org lists `schema:Person` as the expected domain of `schema:birthDate`. All local classes are subclasses of Schema.org classes, and all local terms are documented in English and French.

A musical composition can have several recordings. Contrepoint uses `schema:recordingOf` to link a `schema:MusicRecording` to the corresponding `schema:MusicComposition`. For instance, [Flower](https://w3id.org/contrepoint/id/recording/blackpink/26068) and [Flower (Instrumental)](https://w3id.org/contrepoint/id/listed-recording/blackpink/26056/1/1) are separate recordings of the [same composition](https://w3id.org/contrepoint/id/song/blackpink/26068). A `schema:MusicAlbum` is connected by `schema:albumRelease` to each `schema:MusicRelease` that represents one of its editions.

A tracklist is a `schema:ItemList` attached to an album or a release with `schema:track`. Each entry is a `schema:ListItem` whose `schema:item` is a recording and whose `schema:position` gives its place. Keeping the position on the entry lets the same recording appear at different positions on different releases. This replaces the `trackNumber` property of MusicBrainz JSON-LD, which is absent from Schema.org.

The [ontology documentation](https://w3id.org/contrepoint/ontology) contains a Chowlk diagram of this model.

## Knowledge graph construction

### RDF transformation

The graph uses different identifiers for a wiki page and the entity it describes, a distinction inspired by DBpedia. The page keeps its original wiki URL and is typed as `schema:WebPage`. The entity gets a Contrepoint IRI built from its kind, the wiki, and the page ID, and `schema:mainEntity` links the page to it. The infobox on the page determines the entity's class, and pages without a recognized infobox yield a `schema:Thing`.

The [transformation code](transform/build.py) parses infoboxes with mwparserfromhell. Each wiki uses a different infobox template for songs, namely `Song` on Shaniapedia, `Infobox Song` on the BLACKPINK Wiki, and `Infobox Single/Song` on the Aya Nakamura Wiki. Equivalent fields map to one property, so `producers`, `producer`, and `producer(s)` all become `schema:producer`. A value naming another entity links to it or creates a new entity when none matches. Recognized dates and durations become XSD literals, and placeholders such as `TBA` are ignored.

A link between wiki pages yields `schema:relatedLink` between the pages and `cp:relatedEntity` between their entities. External links also use `schema:relatedLink`. A page's introduction becomes its entity's `schema:description`, and infobox or page images are added with `schema:image`. Tracklists from the page body are attached to the album or release, and lyrics from the `Lyrics` template are attached to the composition.

### MusicBrainz integration

The [matching procedure](extract/musicbrainz.py) looks up the artists, albums, and songs of the wikis through the MusicBrainz JSON API. Artists are matched first so that their MusicBrainz IDs can restrict the search for albums and recordings. Results are filtered by title, artist, year, and duration, and the search accepts a match only when one result remains. When a direct search for a song yields no unique match, the procedure checks the tracklist of the song's album. Some difficult cases were reviewed individually. The procedure identified 37 artists, 54 release groups, and 317 recordings in MusicBrainz. These 408 matches are expressed with `owl:sameAs`. The remaining 15 of the 423 candidates were left unmatched.

Statements from MusicBrainz use the original MusicBrainz IRIs. Wiki and MusicBrainz values can thus coexist in the graph even when they differ. For artists, the graph adds aliases, relations such as band membership, and `schema:sameAs` links to reference pages like Wikidata and Wikipedia. For each matched release group, the procedure gives priority to official releases and compares track titles and durations with the wiki tracklist. The selected release and its tracklist are added to the graph.

### Multilingual labels

Each Contrepoint entity has at most one `rdfs:label` per language. The page title is stored as `schema:name` and tagged with the language of the wiki page, unless its script indicates Korean, Japanese, or Thai. Names whose language cannot be determined are tagged `@und`. Labels in other languages come from interlanguage links, infobox fields with an explicit language, native-script names in the page introduction, and [MusicBrainz artist names marked as primary for a locale](data/musicbrainz_primary_aliases.json). Wiki sources take priority over MusicBrainz. Other names are stored as `schema:alternateName`, and birth and legal names as `cp:birthName` and `cp:personalLegalName`. All labels come from the source data. Among the 707 entities described by wiki pages, 70 have labels in at least two languages.

## Validation

The [SHACL shapes](shacl/shapes.ttl) validate the graph and target every class it uses. Shapes derived from infobox templates link to those templates with `dcterms:source`. Most infobox fields are optional because wiki pages often omit them, but any value present must have the expected type. A recording, for example, needs a name, and its duration must be an `xsd:duration` when given.

The [validation report](shacl/validation-report.ttl) contains five warnings and no results with severity `sh:Violation`. The warnings concern redirect pages whose targets could not be resolved. These pages have no `schema:mainEntity`, and the report states `sh:conforms false`.

An [OOPS!](https://oops.linkeddata.es/) evaluation identified missing property ranges and disjointness axioms. Both were added to the ontology. The remaining findings concern annotations and class declarations for reused Schema.org terms, as well as object properties without explicit inverses.

## Querying and reasoning

Fuseki is configured without a reasoner, so two SPARQL queries compute implicit facts with property paths. Both follow `owl:sameAs` in either direction to find every identifier of an entity.

The [classes query](sparql/classes.rq) collects the types of these identifiers and follows `rdfs:subClassOf` paths to their superclasses. For example, BLACKPINK is typed as `schema:MusicGroup`, so the query also returns `schema:PerformingGroup`, `schema:Organization`, and `schema:Thing`.

The [relations query](sparql/relations.rq) returns the incoming and outgoing relations of all these identifiers and rewrites them with the requested identifier. For example, an album linked to Aya Nakamura through her MusicBrainz IRI also appears when querying her Contrepoint IRI. The `owl:sameAs` triples remain unchanged.

## Linked Data publication

Every Contrepoint entity, class, and property is dereferenceable. Each description is built from the two queries above and contains the implicit facts. The HTTP `Accept` header determines whether the client receives the HTML or the Turtle representation. The local server performs this negotiation itself. For the published version, W3ID answers with a 303 redirect to the corresponding HTML or Turtle file on GitHub Pages.

The HTML page shows the resource's title, its description and image when available, and tables of outgoing and incoming relations. Properties and related resources are hyperlinks.

The WIDOCO documentation is available in English and French and offers a WebVOWL visualization. The SPARQL Explorer is adapted from the [SOSA/SSN Usage Observatory](https://github.com/maximelefrancois86/sosa-ssn-observatory) and uses YASGUI as its query interface.

## Running the project

With Python 3.12, Java 21, Bash, and curl installed, run these commands from the repository root. The first run downloads Fuseki and the Schema.org vocabulary.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
bash ld/start.sh
```

The server uses the committed graph, `data/rdf/contrepoint.ttl`. For example, open [Aya Nakamura](http://127.0.0.1:8080/id/person/aya_nakamura/145) in a browser or request Turtle from the same address.

```bash
curl -H 'Accept: text/turtle' http://127.0.0.1:8080/id/person/aya_nakamura/145
```

Run the two queries against the local SPARQL endpoint at `http://127.0.0.1:3030/contrepoint/sparql`.

```bash
entity=https://w3id.org/contrepoint/id/person/aya_nakamura/145
bash sparql/query.sh sparql/classes.rq "$entity"
bash sparql/query.sh sparql/relations.rq "$entity"
```

To generate the static Linked Data pages and the ontology documentation locally, run the following commands while Fuseki is running.

```bash
python ld/generate.py
bash ld/widoco.sh
```

The commands below rebuild the graph from the stored sources, validate it, and run the tests. The rebuilt `.cache/contrepoint.ttl` does not replace the graph in Fuseki. Resolving image filenames may need network access. Validation exits with code 1 because of the warnings described above.

```bash
python -m pip install pyshacl
python -m transform --output .cache/contrepoint.ttl
python -m pyshacl -s shacl/shapes.ttl .cache/contrepoint.ttl
python -m unittest transform.test_resolution
```

## Use of generative AI

ChatGPT was used to clarify the project requirements, interpret validation results, and translate the ontology into French. Cursor assisted with Python and SPARQL implementation, data extraction, RDF transformation, MusicBrainz matching, ontology design, and multilingual labeling. Both tools were used for language refinement, grammar checking, and spelling correction throughout the documentation.

Everything else was generated by biological minds and hands.