"""MediaWiki API client with a descriptive User-Agent, maxlag, and retries."""

from __future__ import annotations

import time
from typing import Any, Iterator

import requests

from .wikis import USER_AGENT

RETRY_CODES = {"maxlag", "ratelimited", "readonly", "internal_api_error"}


class MediaWikiClient:
    def __init__(self, api_url: str, delay_s: float = 0.4):
        self.api_url = api_url
        self.delay_s = delay_s
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self._last_request = 0.0
        self.requests = 0

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.delay_s:
            time.sleep(self.delay_s - elapsed)
        self._last_request = time.monotonic()

    def get(self, **params: Any) -> dict[str, Any]:
        params.setdefault("format", "json")
        params.setdefault("maxlag", 5)
        last_error: Exception | None = None
        for attempt in range(6):
            self._throttle()
            try:
                response = self.session.get(self.api_url, params=params, timeout=180)
                self.requests += 1
                if response.status_code in {429, 502, 503, 504}:
                    time.sleep(5 * (attempt + 1))
                    continue
                response.raise_for_status()
                data = response.json()
            except (requests.RequestException, ValueError) as exc:
                last_error = exc
                time.sleep(3 * (attempt + 1))
                continue
            error = data.get("error")
            if error:
                code = str(error.get("code", ""))
                if code in RETRY_CODES or "lag" in code:
                    last_error = RuntimeError(str(error))
                    time.sleep(5 * (attempt + 1))
                    continue
                raise RuntimeError(f"API error: {error}")
            return data
        raise RuntimeError(f"API failed after retries: {last_error}")

    def query(self, **params: Any) -> dict[str, Any]:
        params["action"] = "query"
        return self.get(**params)

    def query_all(self, **params: Any) -> Iterator[dict[str, Any]]:
        """Yield every continued query response. params must not include action."""
        current = dict(params)
        guard = 0
        while True:
            data = self.query(**current)
            yield data
            continuation = data.get("continue")
            if not continuation:
                return
            guard += 1
            if guard > 200:
                raise RuntimeError(f"continuation did not finish for {params.get('list') or params.get('prop')}")
            current.update(continuation)

    def siteinfo(self) -> dict[str, Any]:
        data = self.query(meta="siteinfo", siprop="general|statistics|namespaces|namespacealiases")
        return data["query"]

    def site_stats(self) -> dict[str, Any]:
        return self.siteinfo()["statistics"]

    def iter_all_pages(self, namespace: int = 0) -> Iterator[dict[str, Any]]:
        for data in self.query_all(list="allpages", apnamespace=namespace, aplimit="max"):
            yield from data.get("query", {}).get("allpages", [])

    def list_pages(self, namespace: int) -> list[dict[str, Any]]:
        return list(self.iter_all_pages(namespace))

    def parse_page(self, title: str) -> dict[str, Any]:
        """Return wikitext, templates, links, images, and categories for a page."""
        data = self.get(
            action="parse",
            page=title,
            prop="wikitext|templates|links|images|displaytitle|categories",
            disablelimitreport=1,
        )
        parsed = data["parse"]
        return {
            "pageid": parsed.get("pageid"),
            "title": parsed.get("title"),
            "displaytitle": parsed.get("displaytitle"),
            "wikitext": parsed.get("wikitext", {}).get("*", ""),
            "templates": [t.get("*") or t.get("title") for t in parsed.get("templates", [])],
            "links": [
                {"title": link.get("*") or link.get("title"), "ns": link.get("ns")}
                for link in parsed.get("links", [])
            ],
            "images": parsed.get("images", []),
            "categories": [c.get("*") or c.get("title") for c in parsed.get("categories", [])],
        }
