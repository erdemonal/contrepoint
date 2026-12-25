export const DEFAULT_EXAMPLE_ID = "people-and-groups";

export const EXAMPLES = [
  {
    id: "people-and-groups",
    title: "People and groups",
    query: `PREFIX schema: <https://schema.org/>

SELECT ?artist (MIN(STR(?name)) AS ?name)
WHERE {
  VALUES ?type { schema:Person schema:MusicGroup }
  ?artist a ?type ;
          schema:name ?name .
  FILTER(
    STRSTARTS(STR(?artist), "https://w3id.org/contrepoint/id/person/")
    || STRSTARTS(STR(?artist), "https://w3id.org/contrepoint/id/group/")
  )
}
GROUP BY ?artist
ORDER BY ?name
`,
  },
  {
    id: "blackpink-members",
    title: "BLACKPINK members",
    query: `PREFIX schema: <https://schema.org/>

SELECT ?member (MIN(STR(?name)) AS ?name)
WHERE {
  <https://w3id.org/contrepoint/id/group/blackpink/96> schema:member ?member .
  ?member schema:name ?name .
}
GROUP BY ?member
ORDER BY ?name
`,
  },
  {
    id: "shania-albums",
    title: "Shania Twain albums",
    query: `PREFIX schema: <https://schema.org/>
PREFIX owl: <http://www.w3.org/2002/07/owl#>

SELECT ?album (MIN(?name) AS ?name)
WHERE {
  VALUES ?shania { <https://w3id.org/contrepoint/id/person/shaniapedia/161> }
  ?shania (owl:sameAs|^owl:sameAs)* ?artist .
  ?album a schema:MusicAlbum ;
         schema:byArtist ?artist ;
         schema:name ?name .
}
GROUP BY ?album
ORDER BY ?name
`,
  },
  {
    id: "classes",
    title: "Classes of Aya Nakamura",
    query: `PREFIX owl:  <http://www.w3.org/2002/07/owl#>
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT DISTINCT ?class
WHERE {
  VALUES ?entity { <https://w3id.org/contrepoint/id/person/aya_nakamura/145> }
  ?entity (owl:sameAs|^owl:sameAs)* ?equivalent .
  ?equivalent rdf:type ?asserted .
  ?asserted rdfs:subClassOf* ?class .
  FILTER(isIRI(?class))
}
ORDER BY ?class
`,
  },
  {
    id: "relations",
    title: "Relations of Aya Nakamura",
    query: `PREFIX owl: <http://www.w3.org/2002/07/owl#>

SELECT DISTINCT ?direction ?subject ?predicate ?object
WHERE {
  VALUES ?entity { <https://w3id.org/contrepoint/id/person/aya_nakamura/145> }
  ?entity (owl:sameAs|^owl:sameAs)* ?equivalent .
  {
    ?equivalent ?predicate ?rawObject .
  }
  UNION
  {
    ?rawSubject ?predicate ?equivalent .
  }
  FILTER(?predicate != owl:sameAs || BOUND(?rawObject))
  BIND(IF(BOUND(?rawObject), "outgoing", "incoming") AS ?direction)
  BIND(IF(?predicate = owl:sameAs, ?equivalent, IF(BOUND(?rawObject), ?entity, ?rawSubject)) AS ?subject)
  BIND(IF(?predicate = owl:sameAs, ?rawObject, IF(BOUND(?rawObject), ?rawObject, ?entity)) AS ?object)
}
ORDER BY ?direction ?subject ?predicate ?object
`,
  },
  {
    id: "musicbrainz-matches",
    title: "MusicBrainz matches",
    query: `PREFIX owl: <http://www.w3.org/2002/07/owl#>

SELECT (COUNT(DISTINCT ?entity) AS ?matches)
WHERE {
  ?entity owl:sameAs ?musicbrainz .
  FILTER(STRSTARTS(STR(?entity), "https://w3id.org/contrepoint/id/"))
  FILTER(STRSTARTS(STR(?musicbrainz), "https://musicbrainz.org/"))
}
`,
  },
];

export function getExample(id) {
  return EXAMPLES.find((example) => example.id === id) || null;
}
