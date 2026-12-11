"""Thin MediaWiki API client with User-Agent and polite rate limiting."""

from __future__ import annotations

import time
from typing import Any, Iterator

import requests

from .wikis import USER_AGENT


class MediaWikiClient:
    def __init__(self, api_url: str, delay_s: float = 0.5):
        self.api_url = api_url
        self.delay_s = delay_s
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self._last_request = 0.0

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.delay_s:
            time.sleep(self.delay_s - elapsed)
        self._last_request = time.monotonic()

    def get(self, **params: Any) -> dict[str, Any]:
        params.setdefault("format", "json")
        self._throttle()
        response = self.session.get(self.api_url, params=params, timeout=60)
        response.raise_for_status()
        data = response.json()
        if "error" in data:
            raise RuntimeError(f"API error: {data['error']}")
        return data

    def site_stats(self) -> dict[str, Any]:
        data = self.get(action="query", meta="siteinfo", siprop="statistics")
        return data["query"]["statistics"]

    def iter_all_pages(self, namespace: int = 0) -> Iterator[dict[str, Any]]:
        """Yield {pageid, title, ns} for every page in a namespace."""
        cont: dict[str, Any] = {}
        while True:
            data = self.get(
                action="query",
                list="allpages",
                apnamespace=namespace,
                aplimit="max",
                **cont,
            )
            for page in data.get("query", {}).get("allpages", []):
                yield page
            if "continue" not in data:
                break
            cont = data["continue"]

    def parse_page(self, title: str) -> dict[str, Any]:
        """Return wikitext, templates, links, images for a page."""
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
            "templates": [
                t.get("*") or t.get("title") for t in parsed.get("templates", [])
            ],
            "links": [
                {"title": link.get("*") or link.get("title"), "ns": link.get("ns")}
                for link in parsed.get("links", [])
            ],
            "images": parsed.get("images", []),
            "categories": [
                c.get("*") or c.get("title") for c in parsed.get("categories", [])
            ],
        }
