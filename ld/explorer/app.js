import { EXAMPLES, DEFAULT_EXAMPLE_ID, getExample } from "./examples.js?v=20261225b";

const ASSET_VERSION = "20261225b";
const YASGUI_VERSION = "4.2.28";
const YASGUI_DOCS_URL = "https://github.com/TriplyDB/Yasgui/blob/master/docs/yasgui/index.md";

let activeYasgui = null;

function setStatus(msg) {
  const statusEl = document.getElementById("status");
  if (!statusEl) return;
  if (msg) {
    statusEl.hidden = false;
    statusEl.textContent = msg;
  } else {
    statusEl.textContent = "";
    statusEl.hidden = true;
  }
}

export function localEndpoint() {
  return new URL("sparql", import.meta.url).href;
}

function sharedUrlParams() {
  try {
    const hash = window.location.hash;
    if (hash && hash.length > 1) return new URLSearchParams(hash.replace(/^#/, ""));
    if (window.location.search.length > 1) return new URLSearchParams(window.location.search);
  } catch {
  }
  return null;
}

function readSharedQueryFromUrl() {
  const query = sharedUrlParams()?.get("query");
  return query && query.length ? query : null;
}

function readSharedOutputFromUrl() {
  const output = sharedUrlParams()?.get("outputFormat");
  return output && output.length ? output : null;
}

export async function endpointReady() {
  if (!("serviceWorker" in navigator)) {
    throw new Error("Service Workers are not supported in this browser.");
  }
  const scriptUrl = new URL(`./sw.js?v=${ASSET_VERSION}`, import.meta.url);
  const scope = new URL("./", scriptUrl).href;
  const reg = await navigator.serviceWorker.register(scriptUrl, {
    type: "module",
    scope,
    updateViaCache: "none",
  });
  try {
    await reg.update();
  } catch {
  }
  await navigator.serviceWorker.ready;
  if (navigator.serviceWorker.controller) {
    navigator.serviceWorker.controller.postMessage({ type: "warm", assetVersion: ASSET_VERSION });
    return reg;
  }
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Service Worker did not take control in time.")), 30000);
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      clearTimeout(timer);
      resolve();
    }, { once: true });
  });
  if (navigator.serviceWorker.controller) {
    navigator.serviceWorker.controller.postMessage({ type: "warm", assetVersion: ASSET_VERSION });
  }
  return reg;
}

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = src;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("Failed to load " + src));
    document.head.appendChild(script);
  });
}

function loadCss(href) {
  return new Promise((resolve, reject) => {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    link.onload = () => resolve();
    link.onerror = () => reject(new Error("Failed to load " + href));
    document.head.appendChild(link);
  });
}

export function loadExample(id, yasgui = activeYasgui) {
  const example = getExample(id);
  if (!example) throw new Error("Unknown example: " + id);
  if (!yasgui) throw new Error("YASGUI is not initialized.");
  const tab = yasgui.getTab();
  if (!tab || !tab.yasqe) throw new Error("No active YASGUI tab.");
  tab.yasqe.setValue(example.query);
  const select = document.getElementById("example-select");
  if (select && select.value !== id) select.value = id;
  return example;
}

function populateExampleSelect(yasgui) {
  const select = document.getElementById("example-select");
  if (!select) return;
  select.innerHTML = "";
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "Select a query";
  placeholder.disabled = true;
  placeholder.selected = true;
  select.appendChild(placeholder);
  for (const example of EXAMPLES) {
    const option = document.createElement("option");
    option.value = example.id;
    option.textContent = example.title;
    select.appendChild(option);
  }
  select.disabled = false;
  select.addEventListener("change", () => {
    if (!select.value) return;
    loadExample(select.value, yasgui);
  });
}

function lockTab(tab, endpoint) {
  if (!tab) return;
  if (typeof tab.setEndpoint === "function") tab.setEndpoint(endpoint);
  if (tab.yasqe) {
    tab.yasqe.config.requestConfig = () => ({ endpoint, method: "POST" });
  }
}

function applyYasguiHelpLinks(yasgui) {
  const tab = yasgui.getTab();
  if (!tab || !tab.yasr) return;
  const yasr = tab.yasr;
  if (yasr.documentationLink) {
    yasr.documentationLink.href = YASGUI_DOCS_URL;
    yasr.documentationLink.target = "_blank";
    yasr.documentationLink.rel = "noopener noreferrer";
  }
}

export async function initYasgui() {
  const yasguiEl = document.getElementById("yasgui");
  if (!yasguiEl) throw new Error("Missing #yasgui element.");
  const endpoint = localEndpoint();
  const sharedQuery = readSharedQueryFromUrl();
  const sharedOutput = readSharedOutputFromUrl();
  const defaultExample = getExample(DEFAULT_EXAMPLE_ID) || EXAMPLES[0] || null;
  if (!defaultExample) throw new Error("No SPARQL examples available.");

  setStatus("Loading YASGUI…");
  const base = `https://cdn.jsdelivr.net/npm/@triply/yasgui@${YASGUI_VERSION}/build`;
  await loadCss(`${base}/yasgui.min.css`);
  await loadScript(`${base}/yasgui.min.js`);
  if (typeof Yasgui === "undefined") {
    throw new Error("Yasgui global was not defined after script load.");
  }

  const yasgui = new Yasgui(yasguiEl, {
    persistenceId: null,
    populateFromUrl: false,
    copyEndpointOnNewTab: false,
    endpointCatalogueOptions: {
      getData: () => [{ endpoint, title: "Contrepoint (in-browser)" }],
      keys: [],
    },
    requestConfig: () => ({ endpoint, method: "POST" }),
    yasqe: {
      value: sharedQuery || defaultExample.query,
      persistent: null,
    },
    yasr: {
      defaultPlugin: sharedOutput || "table",
      pluginsConfig: { table: { compact: true } },
    },
  });

  function prepareTab(tab) {
    lockTab(tab, endpoint);
    applyYasguiHelpLinks(yasgui);
  }

  prepareTab(yasgui.getTab());
  if (typeof yasgui.on === "function") {
    yasgui.on("tabSelect", () => prepareTab(yasgui.getTab()));
    yasgui.on("tabAdd", (_yasgui, id) => prepareTab(yasgui.getTab(id)));
  }

  populateExampleSelect(yasgui);
  const select = document.getElementById("example-select");
  if (select && !sharedQuery) select.value = defaultExample.id;
  activeYasgui = yasgui;
  setStatus("");
  return yasgui;
}

async function main() {
  try {
    setStatus("Loading the knowledge graph…");
    await endpointReady();
    setStatus("Initializing YASGUI…");
    await initYasgui();
  } catch (err) {
    setStatus("Error: " + (err && err.message ? err.message : err));
    console.error(err);
  }
}

if (document.getElementById("yasgui")) {
  main();
}
