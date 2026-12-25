// In-browser SPARQL 1.1 Protocol endpoint for Contrepoint.
// Adapted from the SOSA/SSN Usage Observatory:
// https://github.com/maximelefrancois86/sosa-ssn-observatory
import { loadStore, runQuery, queryForm, isUpdate } from "./kg-worker.js";

const SCOPE = new URL(self.registration.scope);
const ENDPOINT = new URL("sparql", SCOPE).pathname;
const GRAPH_VERSION = "20261225b";
const GRAPHS = [
  new URL(`../data/contrepoint.ttl?v=${GRAPH_VERSION}`, SCOPE).href,
  new URL(`../data/ontology.ttl?v=${GRAPH_VERSION}`, SCOPE).href,
  new URL(`../data/schemaorg.ttl?v=${GRAPH_VERSION}`, SCOPE).href,
];
let loading = null;
let loadedGraph = null;

const store = () => {
  const key = GRAPHS.join("|");
  if (!loading || loadedGraph !== key) {
    loadedGraph = key;
    loading = loadStore(GRAPHS, () => {}, "text/turtle").catch((error) => {
      loading = null;
      loadedGraph = null;
      throw error;
    });
  }
  return loading.then((result) => result.store);
};

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(Promise.resolve());
});
self.addEventListener("activate", (event) => {
  loading = null;
  loadedGraph = null;
  event.waitUntil(self.clients.claim());
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "warm") event.waitUntil(store().catch(() => {}));
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== SCOPE.origin || url.pathname !== ENDPOINT) return;
  event.respondWith(answer(event.request, url));
});

const HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
};
const reply = (status, body, type) =>
  new Response(body, {
    status,
    headers: { ...HEADERS, "Content-Type": type + "; charset=utf-8" },
  });

function negotiate(accept, graph) {
  const offers = graph
    ? {
        "text/turtle": "turtle",
        "application/x-turtle": "turtle",
        "application/n-triples": "ntriples",
        "text/plain": "ntriples",
        "application/rdf+xml": "rdfxml",
      }
    : {
        "application/sparql-results+json": "json",
        "application/json": "json",
        "application/sparql-results+xml": "xml",
        "application/xml": "xml",
        "text/xml": "xml",
        "text/csv": "csv",
        "text/tab-separated-values": "tsv",
      };
  const ranges = (accept || "")
    .split(",")
    .map((part, i) => {
      const [type, ...params] = part.trim().toLowerCase().split(";");
      const q = params.map((p) => p.trim()).find((p) => p.startsWith("q="));
      return { type: type.trim(), q: q ? Number(q.slice(2)) : 1, i };
    })
    .filter((range) => range.type && range.q > 0)
    .sort((a, b) => b.q - a.q || a.i - b.i);
  for (const range of ranges) if (offers[range.type]) return offers[range.type];
  return graph ? "turtle" : "json";
}

async function answer(request, url) {
  try {
    let query = null;
    if (request.method === "GET" || request.method === "HEAD") {
      query = url.searchParams.get("query");
    } else if (request.method === "POST") {
      const type = (request.headers.get("content-type") || "").toLowerCase();
      const body = await request.text();
      if (type.startsWith("application/sparql-query")) query = body;
      else if (type.startsWith("application/sparql-update") || new URLSearchParams(body).has("update")) {
        return reply(403, "This knowledge graph is read only: SPARQL updates are not accepted.\n", "text/plain");
      } else query = new URLSearchParams(body).get("query");
    } else if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          ...HEADERS,
          Allow: "GET, POST, OPTIONS",
          "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type, Accept",
        },
      });
    } else {
      return reply(405, "Method not allowed: use GET or POST.\n", "text/plain");
    }
    if (!query) {
      return reply(400, "Contrepoint in-browser SPARQL endpoint: send a query with ?query= or POST.\n", "text/plain");
    }
    const form = queryForm(query);
    if (isUpdate(form)) {
      return reply(403, "This knowledge graph is read only: SPARQL updates are not accepted.\n", "text/plain");
    }
    const graph = await store();
    const result = runQuery(
      graph,
      query,
      negotiate(request.headers.get("accept"), form === "CONSTRUCT" || form === "DESCRIBE"),
    );
    return reply(200, request.method === "HEAD" ? null : result.text, result.type);
  } catch (err) {
    const msg = String(err && err.message ? err.message : err);
    return reply(/HTTP \d|fetch|WebAssembly|wasm/i.test(msg) ? 500 : 400, msg + "\n", "text/plain");
  }
}
