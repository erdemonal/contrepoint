from __future__ import annotations

import time
import urllib.parse
from typing import Any, Callable, Iterator

import mwclient
import mwclient.errors
import requests

from .wikis import USER_AGENT

RETRY_CODES = {"maxlag", "ratelimited", "readonly", "internal_api_error"}


def _api_path(api_url: str) -> tuple[str, str, str]:
    parsed = urllib.parse.urlsplit(api_url)
    path = parsed.path or "/"
    if path.endswith("api.php"):
        path = path[: -len("api.php")] or "/"
    if not path.endswith("/"):
        path += "/"
    return parsed.hostname or "", path, parsed.scheme or "https"


class MediaWikiClient:
    def __init__(
        self,
        api_url: str,
        delay_s: float = 0.4,
        site: Any | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ):
        self.api_url = api_url
        self.delay_s = delay_s
        self._sleep = sleeper
        self._last_request = 0.0
        self.requests = 0
        if site is not None:
            self.site = site
            return
        host, path, scheme = _api_path(api_url)
        self.site = mwclient.Site(
            host,
            path=path,
            scheme=scheme,
            clients_useragent=USER_AGENT,
            max_lag=5,
            max_retries=6,
            retry_timeout=5,
            do_init=False,
            connection_options={"timeout": 180},
        )

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.delay_s:
            self._sleep(self.delay_s - elapsed)
        self._last_request = time.monotonic()

    def get(self, **params: Any) -> dict[str, Any]:
        action = params.pop("action")
        params.setdefault("maxlag", 5)
        if "redirects" in params:
            raise RuntimeError("redirects must not be sent; redirect pages are kept as themselves")
        last_error: Exception | None = None
        for attempt in range(6):
            self._throttle()
            try:
                self.requests += 1
                data = self.site.api(action, http_method="POST", **params)
            except mwclient.errors.APIError as exc:
                code = str(exc.code or "")
                if code in RETRY_CODES or "lag" in code:
                    last_error = exc
                    self._sleep(5 * (attempt + 1))
                    continue
                raise RuntimeError(f"API error: {code} {exc}") from exc
            except requests.HTTPError as exc:
                status = exc.response.status_code if exc.response is not None else None
                if status in {429, 502, 503, 504}:
                    last_error = exc
                    self._sleep(5 * (attempt + 1))
                    continue
                raise
            except (
                requests.RequestException,
                mwclient.errors.MaximumRetriesExceeded,
                mwclient.errors.InvalidResponse,
            ) as exc:
                last_error = exc
                self._sleep(3 * (attempt + 1))
                continue
            if not isinstance(data, dict):
                raise RuntimeError(f"API error: response was {type(data).__name__}")
            return data
        raise RuntimeError(f"API failed after retries: {last_error}")

    def query(self, **params: Any) -> dict[str, Any]:
        params["action"] = "query"
        return self.get(**params)

    def query_all(self, **params: Any) -> Iterator[dict[str, Any]]:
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
