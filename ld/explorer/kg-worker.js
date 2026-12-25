// Oxigraph WebAssembly store in a Web Worker for Contrepoint.
// Adapted from the SOSA/SSN Usage Observatory:
// https://github.com/maximelefrancois86/sosa-ssn-observatory
import init, * as oxigraph from "https://cdn.jsdelivr.net/npm/oxigraph@0.5.13/web.js";

const RESULTS = {
  json: "application/sparql-results+json",
  xml: "application/sparql-results+xml",
  csv: "text/csv",
  tsv: "text/tab-separated-values",
};
const GRAPHS = {
  turtle: "text/turtle",
  ntriples: "application/n-triples",
  rdfxml: "application/rdf+xml",
};

export function queryForm(q) {
  const withoutComments = q.replace(/<[^>]*>|#[^\n]*/g, (part) =>
    part.startsWith("<") ? part : " ",
  );
  const body = withoutComments.replace(/\b(PREFIX|BASE)\s+[^<]*<[^>]*>/gi, " ");
  const m = body.match(
    /\b(SELECT|ASK|CONSTRUCT|DESCRIBE|INSERT|DELETE|LOAD|CLEAR|DROP|CREATE|ADD|MOVE|COPY|WITH)\b/i,
  );
  return m ? m[1].toUpperCase() : "SELECT";
}

export const isUpdate = (form) =>
  !["SELECT", "ASK", "CONSTRUCT", "DESCRIBE"].includes(form);

async function fetchText(url, say) {
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  const total = Number(res.headers.get("content-length")) || 0;
  const reader = res.body.getReader();
  const chunks = [];
  let received = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    received += value.length;
    say("download", { received, total });
  }
  const bytes = new Uint8Array(received);
  let off = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, off);
    off += chunk.length;
  }
  if (bytes[0] === 0x1f && bytes[1] === 0x8b) {
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
    return await new Response(stream).text();
  }
  return new TextDecoder().decode(bytes);
}

export async function loadStore(urls, say = () => {}, format = "text/turtle") {
  say("engine");
  await init();
  const store = new oxigraph.Store();
  const t0 = performance.now();
  for (const url of urls) {
    say("download", { received: 0 });
    const text = await fetchText(url, say);
    say("parse", { size: text.length });
    store.load(text, { format });
  }
  return { store, triples: store.size, ms: Math.round(performance.now() - t0) };
}

export function runQuery(store, query, format) {
  const form = queryForm(query);
  if (isUpdate(form)) {
    throw new Error("This knowledge graph is read only: SPARQL updates are not accepted.");
  }
  const graph = form === "CONSTRUCT" || form === "DESCRIBE";
  const table = graph ? GRAPHS : RESULTS;
  const type =
    table[format] ||
    (Object.values(table).includes(format) ? format : Object.values(table)[0]);
  return { form, type, text: store.query(query, { results_format: type }) };
}

let store = null;
let loading = null;

const inServiceWorker =
  typeof ServiceWorkerGlobalScope !== "undefined" &&
  self instanceof ServiceWorkerGlobalScope;

if (!inServiceWorker) {
  const say = (stage, detail = {}) => postMessage({ type: "progress", stage, ...detail });
  onmessage = async (e) => {
    const msg = e.data;
    try {
      if (msg.type === "load") {
        if (!loading) {
          loading = loadStore(msg.urls, say, msg.format || "text/turtle").then((result) => {
            store = result.store;
            return result;
          });
        }
        const { triples, ms } = await loading;
        postMessage({ type: "ready", id: msg.id, triples, ms });
      } else if (msg.type === "query") {
        if (!store) await loading;
        const t0 = performance.now();
        const result = runQuery(store, msg.query, msg.format || "json");
        postMessage({
          type: "result",
          id: msg.id,
          ...result,
          json: result.form === "SELECT" || result.form === "ASK" ? JSON.parse(result.text) : undefined,
          ms: Math.round(performance.now() - t0),
        });
      }
    } catch (err) {
      if (msg.type === "load") loading = null;
      postMessage({
        type: "error",
        id: msg.id,
        message: String(err && err.message ? err.message : err),
      });
    }
  };
}
