from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import mwparserfromhell

from .client import MediaWikiClient
from .store import atomic_json, atomic_jsonl, load_jsonl
from .wikis import USER_AGENT, WIKIS

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "raw"

PREFERRED_PAGE_KEYS = (
    "pageid",
    "title",
    "ns",
    "url",
    "canonicalurl",
    "displaytitle",
    "pagelanguage",
    "redirect",
    "redirect_target",
    "redirect_resolved",
    "redirect_target_ns",
    "revid",
    "revision_timestamp",
    "revision_size",
    "contentmodel",
    "wikitext",
    "templates",
    "links",
    "images",
    "categories",
    "extlinks",
    "langlinks",
    "iwlinks",
    "fandomdescription",
    "pageimage",
    "expanded_infobox",
    "pageprops_other",
    "metadata_retrieved_at",
    "extlinks_retrieved_at",
    "links_checked_at",
)

MAGIC_WORDS = {
    "pagename",
    "pagenamee",
    "fullpagename",
    "fullpagenamee",
    "subpagename",
    "subpagenamee",
    "namespace",
    "namespacenumber",
    "sitename",
    "server",
    "servername",
    "scriptpath",
    "articlepath",
    "fullurl",
    "localurl",
    "currentyear",
    "currentmonth",
    "currentday",
    "currenthour",
    "currenttimestamp",
    "revisionid",
    "revisionday",
    "numberofpages",
    "numberofarticles",
    "numberoffiles",
    "numberofedits",
    "numberofusers",
    "numberofactiveusers",
}

REDIRECT_RE = re.compile(r"^\s*#redirect\s*\[\[([^\]|#]+)", re.I)
NOINCLUDE_RE = re.compile(r"<noinclude\b[^>]*>.*?</noinclude>", re.I | re.S)
INFOBOX_RE = re.compile(r"<\s*infobox\b", re.I)
INVOKE_RE = re.compile(r"#invoke\s*:\s*([^\s|}]+)", re.I)
FILE_RE = re.compile(r"\[\[(?:File|Image):([^\]|#]+)", re.I)
GALLERY_RE = re.compile(r"<gallery\b[^>]*>(.*?)</gallery>", re.I | re.S)
REQUIRE_RE = re.compile(r"""require\s*\(\s*['\"]Module:([^'\"]+)['\"]""", re.I)
BROKEN_BR_RE = re.compile(r"<br\s*<", re.I)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def chunks(items: list[Any], size: int) -> list[list[Any]]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def page_key(title: str) -> str:
    text = re.sub(r"\s+", " ", (title or "").replace("_", " ").strip())
    if not text:
        return ""
    return text[0].casefold() + text[1:]


def title_key(title: str) -> str:
    text = (title or "").replace("_", " ").strip()
    if text.lower().startswith("template:"):
        text = text.split(":", 1)[1].strip()
    return page_key(text)


def redirect_target(wikitext: str) -> str | None:
    match = REDIRECT_RE.match(wikitext or "")
    if not match:
        return None
    return match.group(1).replace("_", " ").strip()


def runtime_wikitext(wikitext: str) -> str:
    return NOINCLUDE_RE.sub("", wikitext or "")


def order_record(record: dict[str, Any], preferred: tuple[str, ...]) -> dict[str, Any]:
    ordered: dict[str, Any] = {}
    for key in preferred:
        if key in record:
            ordered[key] = record[key]
    for key in sorted(record):
        if key not in ordered:
            ordered[key] = record[key]
    return ordered


def file_key(name: str) -> str:
    text = re.sub(r"\s+", " ", (name or "").strip().replace("_", " ")).strip()
    lower = text.lower()
    if lower.startswith("file:") or lower.startswith("image:"):
        rest = text.split(":", 1)[1]
    else:
        rest = text
    rest = re.sub(r"\s+", " ", rest).strip()
    if not rest:
        return "File:"
    return "File:" + rest[0].casefold() + rest[1:]


def gallery_files(wikitext: str) -> list[str]:
    names: list[str] = []
    for block in GALLERY_RE.findall(wikitext or ""):
        for line in block.splitlines():
            line = line.strip()
            if not line or line.startswith("<"):
                continue
            filename = line.split("|", 1)[0].strip()
            if filename:
                names.append(filename)
    return names


def referenced_media(pages: list[dict[str, Any]], templates: list[dict[str, Any]]) -> list[str]:
    found: list[str] = []
    for page in pages:
        found.extend(page.get("images") or [])
        found.extend(match.group(1).strip() for match in FILE_RE.finditer(page.get("wikitext") or ""))
        found.extend(gallery_files(page.get("wikitext") or ""))
    for template in templates:
        text = template.get("wikitext") or ""
        found.extend(match.group(1).strip() for match in FILE_RE.finditer(text))
        found.extend(gallery_files(text))
    return found


def namespace_note(namespace: dict[str, Any]) -> tuple[str, str, bool]:
    canonical = (namespace.get("canonical") or namespace.get("*") or "").lower()
    content = "content" in namespace
    if content:
        return (
            "content",
            "Encyclopedic content namespace. Every page is stored in pages.jsonl.",
            True,
        )
    if canonical == "template":
        return (
            "template",
            "Infobox definitions, aliases, documentation, and the rest of the template namespace are stored in templates.jsonl.",
            True,
        )
    if canonical == "module":
        return (
            "module",
            "Scribunto modules are stored in modules.jsonl. Modules reachable from infoboxes are marked.",
            True,
        )
    if canonical == "file":
        return (
            "media",
            "File-page bodies are not copied. Original URLs and metadata are stored in media.jsonl for files referenced by pages or templates.",
            False,
        )
    if canonical == "category":
        return (
            "category",
            "Category membership is stored on each page. Infobox categories are enumerated; category-page wikitext is not a separate article.",
            False,
        )
    if canonical in {"template talk", "module talk"}:
        return (
            "documentation",
            "Talk pages are not the Fandom documentation convention. /doc subpages in the template or module namespace are stored instead.",
            False,
        )
    return (
        "community",
        "Discussion, user, forum, or project namespace. It is not part of the encyclopedic snapshot.",
        False,
    )


def merge_api_page(parts: list[dict[str, Any]]) -> dict[str, Any]:
    merged: dict[str, Any] = {"langlinks": [], "iwlinks": [], "extlinks": [], "categories": [], "links": [], "revisions": []}
    saw_pageprops = False
    for part in parts:
        for key, value in part.items():
            if key in {"langlinks", "iwlinks", "extlinks", "categories", "links", "revisions"}:
                merged[key].extend(value or [])
            elif key == "pageprops":
                saw_pageprops = True
                merged.setdefault("pageprops", {}).update(value or {})
            elif key == "redirect":
                merged["redirect"] = True
            elif value is not None:
                merged[key] = value
        if "redirect" in part:
            merged["redirect"] = True
    merged["_saw_pageprops"] = saw_pageprops
    return merged


def query_by_ids(client: MediaWikiClient, pageids: list[int], batch_size: int, **props: Any) -> dict[int, dict[str, Any]]:
    collected: dict[int, list[dict[str, Any]]] = {}
    for batch in chunks(pageids, batch_size):
        params: dict[str, Any] = dict(props)
        params["pageids"] = "|".join(str(pageid) for pageid in batch)
        for data in client.query_all(**params):
            for page in data.get("query", {}).get("pages", {}).values():
                pageid = page.get("pageid")
                if pageid is None:
                    continue
                collected.setdefault(pageid, []).append(page)
    return {pageid: merge_api_page(parts) for pageid, parts in collected.items()}


def query_ids_resilient(
    client: MediaWikiClient,
    pageids: list[int],
    issues: list[dict[str, Any]],
    **props: Any,
) -> dict[int, dict[str, Any]]:
    if not pageids:
        return {}
    try:
        return query_by_ids(client, pageids, max(len(pageids), 1), **props)
    except RuntimeError as exc:
        text = str(exc)
        if text.startswith("API error"):
            raise
        if len(pageids) == 1:
            issues.append({"type": "metadata_unavailable", "pageid": pageids[0], "detail": text})
            return {}
        mid = len(pageids) // 2
        left = query_ids_resilient(client, pageids[:mid], issues, **props)
        right = query_ids_resilient(client, pageids[mid:], issues, **props)
        return {**left, **right}


def query_by_titles(client: MediaWikiClient, titles: list[str], batch_size: int, **props: Any) -> dict[str, dict[str, Any]]:
    collected: dict[str, list[dict[str, Any]]] = {}
    safe = [title for title in titles if "|" not in title]
    unsafe = [title for title in titles if "|" in title]
    for batch in chunks(safe, batch_size) + [[title] for title in unsafe]:
        params: dict[str, Any] = dict(props)
        params["titles"] = "|".join(batch)
        for data in client.query_all(**params):
            for page in data.get("query", {}).get("pages", {}).values():
                title = page.get("title") or ""
                collected.setdefault(title, []).append(page)
    return {title: merge_api_page(parts) for title, parts in collected.items()}


def api_page_missing(page: dict[str, Any] | None) -> bool:
    return page is None or "missing" in page


def dedupe_dicts(items: list[dict[str, Any]], key_fields: tuple[str, ...]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, ...]] = set()
    unique: list[dict[str, Any]] = []
    for item in items:
        identity = tuple(item.get(field) for field in key_fields)
        if identity in seen:
            continue
        seen.add(identity)
        unique.append(item)
    return unique


def langlink_record(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "lang": item.get("lang"),
        "title": item.get("*") or item.get("title"),
        "url": item.get("url"),
        "langname": item.get("langname"),
        "autonym": item.get("autonym"),
    }


def iwlink_record(item: dict[str, Any]) -> dict[str, Any]:
    return {"prefix": item.get("prefix"), "title": item.get("*") or item.get("title"), "url": item.get("url")}


def pageimage_record(page: dict[str, Any]) -> dict[str, Any] | None:
    original = page.get("original") or {}
    thumbnail = page.get("thumbnail") or {}
    if not page.get("pageimage") and not original and not thumbnail:
        return None
    return {
        "name": page.get("pageimage"),
        "original_url": original.get("source"),
        "original_width": original.get("width"),
        "original_height": original.get("height"),
        "thumbnail_url": thumbnail.get("source"),
        "thumbnail_width": thumbnail.get("width"),
        "thumbnail_height": thumbnail.get("height"),
    }


def apply_metadata(record: dict[str, Any], page: dict[str, Any], retrieved_at: str) -> None:
    if page.get("fullurl"):
        record["url"] = page["fullurl"]
    if page.get("canonicalurl"):
        record["canonicalurl"] = page["canonicalurl"]
    record["redirect"] = bool(page.get("redirect"))
    record["redirect_target"] = redirect_target(record.get("wikitext") or "")
    revision = (page.get("revisions") or [None])[0] or {}
    revid = revision.get("revid") or page.get("lastrevid")
    if revid:
        record["revid"] = revid
    elif "revid" not in record:
        record["revid"] = None
    if revision.get("timestamp"):
        record["revision_timestamp"] = revision["timestamp"]
    elif "revision_timestamp" not in record:
        record["revision_timestamp"] = None
    if revision.get("size") is not None:
        record["revision_size"] = revision.get("size")
    elif page.get("length") is not None:
        record["revision_size"] = page.get("length")
    elif "revision_size" not in record:
        record["revision_size"] = None
    contentmodel = page.get("contentmodel") or revision.get("contentmodel")
    if contentmodel:
        record["contentmodel"] = contentmodel
    elif "contentmodel" not in record:
        record["contentmodel"] = None
    if page.get("pagelanguage"):
        record["pagelanguage"] = page["pagelanguage"]
    elif "pagelanguage" not in record:
        record["pagelanguage"] = None
    langlinks = dedupe_dicts(
        [langlink_record(item) for item in page.get("langlinks") or []],
        ("lang", "title", "url"),
    )
    if langlinks or "langlinks" not in record:
        record["langlinks"] = langlinks
    iwlinks = dedupe_dicts(
        [iwlink_record(item) for item in page.get("iwlinks") or []],
        ("prefix", "title", "url"),
    )
    if iwlinks or "iwlinks" not in record:
        record["iwlinks"] = iwlinks
    props = page.get("pageprops") or {}
    if "fandomdescription" in props:
        record["fandomdescription"] = props.get("fandomdescription")
    elif "fandomdescription" not in record:
        record["fandomdescription"] = None
    raw_infobox = props.get("infoboxes")
    if raw_infobox:
        try:
            record["expanded_infobox"] = json.loads(raw_infobox)
            record.pop("_expanded_infobox_error", None)
        except json.JSONDecodeError:
            record["_expanded_infobox_error"] = True
            if "expanded_infobox" not in record:
                record["expanded_infobox"] = None
    elif "expanded_infobox" not in record:
        record["expanded_infobox"] = None
    if props or "pageprops_other" not in record:
        record["pageprops_other"] = {
            key: value for key, value in props.items() if key not in {"fandomdescription", "infoboxes"}
        }
    image = pageimage_record(page)
    if image and (image.get("original_url") or image.get("thumbnail_url") or image.get("name")):
        record["pageimage"] = image
    elif "pageimage" not in record:
        record["pageimage"] = None
    record["metadata_retrieved_at"] = retrieved_at


def apply_extlinks(record: dict[str, Any], page: dict[str, Any], retrieved_at: str) -> None:
    urls: list[str] = []
    seen: set[str] = set()
    for item in page.get("extlinks") or []:
        url = item.get("*") or item.get("url")
        if url and url not in seen:
            seen.add(url)
            urls.append(url)
    if urls or "extlinks" not in record:
        record["extlinks"] = urls
    record["extlinks_retrieved_at"] = retrieved_at


def link_identity(item: dict[str, Any]) -> tuple[Any, str]:
    title = (item.get("title") or "").replace("_", " ")
    return (item.get("ns"), re.sub(r"\s+", " ", title).strip())


def category_name(item: Any) -> str:
    if isinstance(item, str):
        raw = item
    else:
        raw = str(item.get("title") or item.get("*") or "")
    return re.sub(r"\s+", " ", raw.replace("_", " ")).strip()


def category_identity(item: Any) -> str:
    name = category_name(item)
    if name.lower().startswith("category:"):
        name = name.split(":", 1)[1].strip()
    return name


def usable_filename(name: str) -> bool:
    if not name or "|" in name or any(char in name for char in "{}<>#\n\r"):
        return False
    base = name.split(":", 1)[-1].strip()
    return bool(base) and base not in {"...", ".", ".."}


def verify_links(record: dict[str, Any], page: dict[str, Any], retrieved_at: str, issues: list[dict[str, Any]]) -> None:
    api_links = dedupe_dicts(
        [{"title": item.get("title") or item.get("*"), "ns": item.get("ns")} for item in page.get("links") or []],
        ("ns", "title"),
    )
    api_categories = []
    seen_categories: set[str] = set()
    for item in page.get("categories") or []:
        name = category_name(item)
        if name and name not in seen_categories:
            seen_categories.add(name)
            api_categories.append(name)
    existing_links = {link_identity(item) for item in record.get("links") or []}
    fetched_links = {link_identity(item) for item in api_links}
    existing_categories = {category_identity(item) for item in record.get("categories") or []}
    fetched_categories = {category_identity(item) for item in api_categories}
    if not record.get("links") and api_links:
        record["links"] = api_links
    elif existing_links != fetched_links:
        record["links_api"] = api_links
        issues.append(
            {
                "type": "links_mismatch",
                "title": record.get("title"),
                "stored": len(existing_links),
                "api": len(fetched_links),
                "only_stored": len(existing_links - fetched_links),
                "only_api": len(fetched_links - existing_links),
            }
        )
    if not record.get("categories") and api_categories:
        record["categories"] = api_categories
    elif existing_categories != fetched_categories:
        record["categories_api"] = api_categories
        issues.append(
            {
                "type": "categories_mismatch",
                "title": record.get("title"),
                "stored": sorted(existing_categories - fetched_categories)[:12],
                "api": sorted(fetched_categories - existing_categories)[:12],
            }
        )
    record["links_checked_at"] = retrieved_at


def needs_metadata(record: dict[str, Any]) -> bool:
    required = (
        "metadata_retrieved_at",
        "revid",
        "redirect",
        "langlinks",
        "iwlinks",
        "fandomdescription",
        "pageimage",
        "expanded_infobox",
    )
    return any(key not in record for key in required)


def refresh_wikitext(client: MediaWikiClient, record: dict[str, Any]) -> None:
    parsed = client.parse_page(record["title"])
    if not parsed.get("wikitext"):
        return
    record["wikitext"] = parsed["wikitext"]
    record["displaytitle"] = parsed.get("displaytitle") or record.get("displaytitle")
    record["templates"] = parsed.get("templates") or []
    record["links"] = parsed.get("links") or []
    record["images"] = parsed.get("images") or []
    record["categories"] = parsed.get("categories") or []
    record["wikitext_refreshed"] = True
    record.pop("links_checked_at", None)
    record.pop("links_api", None)
    record.pop("categories_api", None)


def maybe_refresh_wikitext(client: MediaWikiClient, record: dict[str, Any]) -> None:
    size = record.get("revision_size")
    if size is None or "wikitext" not in record:
        return
    actual = len(record["wikitext"].encode("utf-8"))
    if actual != size:
        print(f"  wikitext refresh {record.get('title')}: stored {actual} live {size}", flush=True)
        refresh_wikitext(client, record)


def template_calls(wikitext: str) -> list[str]:
    try:
        code = mwparserfromhell.parse(runtime_wikitext(wikitext))
    except mwparserfromhell.parser.ParserError:
        return []
    names: list[str] = []
    for template in code.filter_templates(recursive=True):
        name = re.sub(r"\s+", " ", str(template.name).strip())
        if not name or name.startswith("#") or name.upper().startswith("DISPLAYTITLE"):
            continue
        head = name.split(":", 1)[0].strip().casefold()
        if head in MAGIC_WORDS and ":" not in name:
            continue
        names.append(name)
    return names


def invoked_modules(wikitext: str) -> list[str]:
    return [match.group(1).strip() for match in INVOKE_RE.finditer(runtime_wikitext(wikitext))]


def is_infobox_source(wikitext: str) -> bool:
    return bool(INFOBOX_RE.search(runtime_wikitext(wikitext)))


def slot_wikitext(page: dict[str, Any]) -> str:
    revision = (page.get("revisions") or [None])[0] or {}
    slot = (revision.get("slots") or {}).get("main") or {}
    return slot.get("*") or slot.get("content") or revision.get("*") or ""


def new_page_record(client: MediaWikiClient, wiki: dict[str, str], title: str, namespace: int, pageid: int | None) -> dict[str, Any]:
    parsed = client.parse_page(title)
    return {
        "pageid": parsed.get("pageid") or pageid,
        "title": title,
        "ns": namespace,
        "url": wiki["base"] + title.replace(" ", "_"),
        "displaytitle": parsed.get("displaytitle"),
        "wikitext": parsed.get("wikitext") or "",
        "templates": parsed.get("templates") or [],
        "links": parsed.get("links") or [],
        "images": parsed.get("images") or [],
        "categories": parsed.get("categories") or [],
    }


def load_pages(path: Path) -> list[dict[str, Any]]:
    return load_jsonl(path)


def save_pages(path: Path, records: list[dict[str, Any]], original_wikitext: dict[int, str]) -> None:
    ordered = [order_record(record, PREFERRED_PAGE_KEYS) for record in records]
    for record in ordered:
        pageid = record.get("pageid")
        previous = original_wikitext.get(pageid)
        if previous is not None and record.get("wikitext") != previous and not record.get("wikitext_refreshed"):
            raise RuntimeError(f"Refusing to rewrite wikitext for page {pageid} {record.get('title')}")
    atomic_jsonl(path, ordered)


def classify_templates(
    templates: list[dict[str, Any]],
    category_members: set[str],
) -> None:
    by_key = {title_key(item["title"]): item for item in templates if item.get("title")}
    for item in templates:
        text = item.get("wikitext") or ""
        item["redirect_target"] = redirect_target(text)
        item["redirect"] = bool(item["redirect_target"]) or text.lstrip().lower().startswith("#redirect")
        item["is_documentation"] = item["title"].endswith("/doc")
        item["is_infobox"] = is_infobox_source(text) and not item["is_documentation"]
        item["in_infobox_category"] = title_key(item["title"]) in {title_key(name) for name in category_members}
        item["is_infobox_alias"] = False
        item["is_dependency"] = False
    for item in templates:
        if not item.get("redirect_target"):
            continue
        target = item["redirect_target"]
        if not target.lower().startswith("template:"):
            target = "Template:" + target
        target_key = title_key(target)
        seen = {title_key(item["title"])}
        guard = 0
        while target_key in by_key and guard < 6 and target_key not in seen:
            seen.add(target_key)
            target_item = by_key[target_key]
            if target_item.get("is_infobox"):
                item["is_infobox_alias"] = True
                break
            nxt = target_item.get("redirect_target")
            if not nxt:
                break
            if not str(nxt).lower().startswith("template:"):
                nxt = "Template:" + str(nxt)
            target_key = title_key(nxt)
            guard += 1
    seeds = [title_key(item["title"]) for item in templates if item.get("is_infobox")]
    seen_deps: set[str] = set()
    stack = list(seeds)
    while stack:
        key = stack.pop()
        if key in seen_deps:
            continue
        seen_deps.add(key)
        item = by_key.get(key)
        if item is None:
            continue
        if not item.get("is_infobox"):
            item["is_dependency"] = True
        for name in template_calls(item.get("wikitext") or ""):
            stack.append(title_key(name if name.lower().startswith("template:") else "Template:" + name))


def module_required(modules: list[dict[str, Any]], templates: list[dict[str, Any]]) -> None:
    needed: set[str] = set()
    sources = [
        item.get("wikitext") or ""
        for item in templates
        if item.get("is_infobox") or item.get("is_dependency") or item.get("is_infobox_alias")
    ]
    for text in sources:
        for name in invoked_modules(text):
            needed.add(title_key("Module:" + name))
    changed = True
    by_key = {title_key(item["title"]): item for item in modules}
    while changed:
        changed = False
        for key in list(needed):
            item = by_key.get(key)
            if not item:
                continue
            for match in REQUIRE_RE.finditer(item.get("wikitext") or ""):
                dep = title_key("Module:" + match.group(1))
                if dep not in needed:
                    needed.add(dep)
                    changed = True
    for item in modules:
        item["required_by_infobox"] = title_key(item["title"]) in needed


REQUIRED_PAGE_FIELDS = (
    "pageid",
    "title",
    "ns",
    "url",
    "canonicalurl",
    "wikitext",
    "extlinks",
    "langlinks",
    "iwlinks",
    "fandomdescription",
    "pageimage",
    "expanded_infobox",
    "revid",
    "revision_timestamp",
    "redirect",
    "redirect_target",
)


def project_namespace_name(namespaces: list[dict[str, Any]] | None) -> str:
    for namespace in namespaces or []:
        if namespace.get("id") == 4:
            return str(namespace.get("local") or namespace.get("*") or "")
    return ""


def _compact_namespace(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def stored_link_namespace(page: dict[str, Any], target: str) -> Any:
    for source in (page.get("links") or [], page.get("links_api") or []):
        for link in source:
            if link.get("title") == target:
                return link.get("ns")
    return None


def redirect_discrepancy(
    page: dict[str, Any],
    namespaces: list[dict[str, Any]] | None,
    nearby: dict[str, Any] | None = None,
) -> dict[str, Any]:
    target = page.get("redirect_target") or ""
    project = project_namespace_name(namespaces)
    prefix, separator, rest = target.partition(":")
    link_ns = stored_link_namespace(page, target)
    spacing_mismatch = bool(
        separator and project and _compact_namespace(prefix) == _compact_namespace(project) and prefix != project
    )
    canonical_title = f"{project}:{rest}" if spacing_mismatch else None
    if spacing_mismatch:
        explanation = (
            f"The wikitext redirects to [[{target}]]. The project namespace is {project!r}. "
            f"{prefix!r} is a different string, and the stored link is in namespace {link_ns}, "
            f"so MediaWiki looks up a main-namespace page. That page is not in the inventory, "
            f"and the redirect stays unresolved. [[{canonical_title}]] is a different title. "
            "The redirect does not point there."
        )
        if nearby and not nearby.get("missing"):
            explanation += (
                f" That project page exists as page {nearby.get('pageid')} in namespace {nearby.get('ns')}."
            )
        elif nearby and nearby.get("missing"):
            explanation += " That project title was also absent when checked."
    else:
        explanation = (
            "The redirect target is not in the downloaded inventory and was not found as a live page."
        )
    return {
        "title": page.get("title"),
        "target": target,
        "stored_link_namespace": link_ns,
        "project_namespace": project,
        "namespace_spelling_mismatch": spacing_mismatch,
        "canonical_project_title": canonical_title,
        "nearby_page": nearby,
        "explanation": explanation,
    }


def snapshot_integrity(
    pages: list[dict[str, Any]],
    templates: list[dict[str, Any]],
    modules: list[dict[str, Any]],
    media: list[dict[str, Any]],
    meta: dict[str, Any],
) -> dict[str, Any]:
    pageids: dict[Any, str] = {}
    titles: dict[str, Any] = {}
    duplicate_pageids = []
    duplicate_titles = []
    missing_required: dict[str, list[str]] = {}
    empty_wikitext = []
    size_mismatches = []
    for page in pages:
        pageid = page.get("pageid")
        title = page.get("title")
        if pageid in pageids:
            duplicate_pageids.append(pageid)
        else:
            pageids[pageid] = title
        if title in titles:
            duplicate_titles.append(title)
        else:
            titles[title] = pageid
        for field in REQUIRED_PAGE_FIELDS:
            if field not in page:
                missing_required.setdefault(field, []).append(title)
        text = page.get("wikitext")
        if not isinstance(text, str) or text == "":
            empty_wikitext.append(title)
        elif page.get("revision_size") is not None and len(text.encode("utf-8")) != page["revision_size"]:
            size_mismatches.append(title)
    content_mismatches = []
    live_counts = (meta.get("live_inventory") or {}).get("content_namespace_counts") or {}
    downloaded = meta.get("downloaded_by_namespace") or {}
    for namespace, count in live_counts.items():
        if str(namespace) in downloaded:
            stored = downloaded[str(namespace)]
        elif namespace in downloaded:
            stored = downloaded[namespace]
        else:
            stored = 0
        if stored != count:
            content_mismatches.append({"namespace": namespace, "live": count, "downloaded": stored})
    return {
        "duplicate_pageids": duplicate_pageids,
        "duplicate_titles": duplicate_titles,
        "missing_required_fields": {field: titles[:8] for field, titles in missing_required.items()},
        "missing_required_field_counts": {field: len(titles) for field, titles in missing_required.items()},
        "empty_wikitext": empty_wikitext[:8],
        "empty_wikitext_count": len(empty_wikitext),
        "wikitext_size_mismatches": size_mismatches[:8],
        "wikitext_size_mismatch_count": len(size_mismatches),
        "templates_missing_body": [item.get("title") for item in templates if not item.get("wikitext")][:8],
        "templates_missing_body_count": sum(1 for item in templates if not item.get("wikitext")),
        "modules_missing_body": [item.get("title") for item in modules if not item.get("wikitext")][:8],
        "modules_missing_body_count": sum(1 for item in modules if not item.get("wikitext")),
        "media_unclassified_count": sum(
            1 for item in media if not item.get("url") and item.get("missing") is not True
        ),
        "content_count_mismatches": content_mismatches,
    }


def integrity_needs_api(integrity: dict[str, Any]) -> bool:
    return bool(
        integrity["missing_required_field_counts"]
        or integrity["empty_wikitext_count"]
        or integrity["wikitext_size_mismatch_count"]
        or integrity["templates_missing_body_count"]
        or integrity["modules_missing_body_count"]
        or integrity["media_unclassified_count"]
        or integrity["content_count_mismatches"]
    )


def unresolved_redirect_issue(
    client: MediaWikiClient | None,
    page: dict[str, Any],
    namespaces: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    finding = redirect_discrepancy(page, namespaces)
    nearby = None
    if client is not None and finding["namespace_spelling_mismatch"] and finding["canonical_project_title"]:
        data = client.query(titles=finding["canonical_project_title"], prop="info")
        live_pages = list(data.get("query", {}).get("pages", {}).values())
        if live_pages:
            live = live_pages[0]
            nearby = {
                "title": live.get("title"),
                "pageid": live.get("pageid"),
                "ns": live.get("ns"),
                "missing": "missing" in live,
            }
            finding = redirect_discrepancy(page, namespaces, nearby)
    issue = {
        "type": "unresolved_redirect",
        "title": page.get("title"),
        "target": page.get("redirect_target"),
        "detail": finding["explanation"],
    }
    if nearby:
        issue["nearby_page"] = nearby
    return issue


def malformed_issues(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for page in pages:
        text = page.get("wikitext") or ""
        if BROKEN_BR_RE.search(text):
            issues.append(
                {
                    "type": "malformed_source",
                    "title": page.get("title"),
                    "detail": "The stored wiki source contains a broken <br tag. It is preserved as published.",
                }
            )
        try:
            mwparserfromhell.parse(text)
        except mwparserfromhell.parser.ParserError as exc:
            issues.append({"type": "wikitext_parse_error", "title": page.get("title"), "detail": str(exc)})
    return issues


def build_audit(
    name: str,
    meta: dict[str, Any],
    pages: list[dict[str, Any]],
    templates: list[dict[str, Any]],
    modules: list[dict[str, Any]],
    media: list[dict[str, Any]],
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    def field_coverage(key: str) -> dict[str, int]:
        present = sum(1 for page in pages if key in page)
        missing_field = len(pages) - present
        nonempty = 0
        empty = 0
        absent_value = 0
        false_count = 0
        for page in pages:
            if key not in page:
                continue
            value = page.get(key)
            if value is None:
                absent_value += 1
            elif isinstance(value, bool):
                if value:
                    nonempty += 1
                else:
                    false_count += 1
            elif value == "" or value == [] or value == {}:
                empty += 1
            else:
                nonempty += 1
        return {
            "pages": len(pages),
            "field_present": present,
            "field_absent": missing_field,
            "nonempty": nonempty,
            "empty": empty,
            "false": false_count,
            "json_null": absent_value,
        }

    redirects = [page for page in pages if page.get("redirect") or redirect_target(page.get("wikitext") or "")]
    unresolved = [issue for issue in issues if issue.get("type") == "unresolved_redirect"]
    infoboxes = [item for item in templates if item.get("is_infobox")]
    aliases = [item for item in templates if item.get("is_infobox_alias")]
    docs = [item for item in templates if item.get("is_documentation")]
    dependencies = [item for item in templates if item.get("is_dependency")]
    category_only = [
        item["title"]
        for item in templates
        if item.get("in_infobox_category") and not item.get("is_infobox") and not item.get("is_infobox_alias")
    ]
    by_key = {title_key(item["title"]): item for item in templates}
    alias_to = {}
    for item in aliases:
        alias_to[title_key(item["title"])] = title_key(
            item["redirect_target"]
            if str(item.get("redirect_target", "")).lower().startswith("template:")
            else "Template:" + str(item.get("redirect_target"))
        )

    def resolves_infobox(name: str) -> bool:
        key = title_key(name if name.lower().startswith("template:") else "Template:" + name)
        seen: set[str] = set()
        while key in alias_to and key not in seen:
            seen.add(key)
            key = alias_to[key]
        item = by_key.get(key)
        return bool(item and item.get("is_infobox"))

    invoked_pages = 0
    missing_expansion = []
    unknown_templates: set[str] = set()
    for page in pages:
        if page.get("redirect") or redirect_target(page.get("wikitext") or ""):
            continue
        calls = template_calls(page.get("wikitext") or "")
        try:
            code = mwparserfromhell.parse(page.get("wikitext") or "")
            top = [re.sub(r"\s+", " ", str(template.name).strip()) for template in code.filter_templates(recursive=False)]
        except mwparserfromhell.parser.ParserError:
            top = calls
        hit = False
        for call_name in top:
            if call_name.startswith("#") or call_name.upper().startswith("DISPLAYTITLE"):
                continue
            if resolves_infobox(call_name):
                hit = True
            else:
                key = title_key(call_name if call_name.lower().startswith("template:") else "Template:" + call_name)
                head = call_name.split(":", 1)[0].casefold()
                if head not in MAGIC_WORDS and key not in by_key and not call_name.startswith("#"):
                    unknown_templates.add(call_name)
        if hit:
            invoked_pages += 1
            if page.get("expanded_infobox") in (None, [], {}):
                missing_expansion.append(page.get("title"))

    media_missing = [item["title"] for item in media if item.get("missing") or not item.get("url")]
    media_with_url = sum(1 for item in media if item.get("url"))
    templatedata_pages = [
        item["title"] for item in templates if isinstance(item.get("templatedata"), dict) and item["templatedata"].get("params")
    ]
    infobox_without_doc = []
    doc_keys = {title_key(item["title"]) for item in docs}
    for item in infoboxes:
        doc_key = title_key(item["title"] + "/doc")
        has_noinclude = "<noinclude" in (item.get("wikitext") or "").lower()
        if doc_key not in doc_keys and not has_noinclude and item["title"] not in templatedata_pages:
            infobox_without_doc.append(item["title"])

    image_url_pages = 0
    for page in pages:
        image = page.get("pageimage")
        if isinstance(image, dict) and image.get("original_url"):
            image_url_pages += 1

    integrity = snapshot_integrity(pages, templates, modules, media, meta)
    nearby_by_title = {
        issue.get("title"): issue.get("nearby_page")
        for issue in issues
        if issue.get("type") == "unresolved_redirect" and issue.get("nearby_page")
    }
    discrepancies = [
        redirect_discrepancy(page, meta.get("namespaces"), nearby_by_title.get(page.get("title")))
        for page in pages
        if page.get("redirect_resolved") == "unresolved"
    ]
    gap_reasons = []
    if missing_expansion:
        gap_reasons.append(
            "Some pages invoke an infobox but have no expanded infobox payload."
        )
    if integrity_needs_api(integrity):
        gap_reasons.append(
            "A required field, wikitext body, revision size, namespace count, or media record is incomplete."
        )
    if integrity["duplicate_pageids"] or integrity["duplicate_titles"]:
        gap_reasons.append("The snapshot contains duplicate page ids or titles.")
    offline_ready = not missing_expansion and not integrity_needs_api(integrity) and not (
        integrity["duplicate_pageids"] or integrity["duplicate_titles"]
    )
    return {
        "wiki": name,
        "generated_at": now_iso(),
        "live": meta.get("live_inventory"),
        "downloaded_pages": len(pages),
        "downloaded_by_namespace": meta.get("downloaded_by_namespace"),
        "namespace_coverage": meta.get("namespaces"),
        "redirects": {
            "pages": len(redirects),
            "unresolved": unresolved,
            "discrepancies": discrepancies,
        },
        "integrity": integrity,
        "extraction_gap_reasons": gap_reasons,
        "metadata_coverage": {
            "url": field_coverage("url"),
            "canonicalurl": field_coverage("canonicalurl"),
            "extlinks": field_coverage("extlinks"),
            "langlinks": field_coverage("langlinks"),
            "iwlinks": field_coverage("iwlinks"),
            "fandomdescription": field_coverage("fandomdescription"),
            "pageimage": {
                **field_coverage("pageimage"),
                "with_original_url": image_url_pages,
            },
            "expanded_infobox": field_coverage("expanded_infobox"),
            "revid": field_coverage("revid"),
            "revision_timestamp": field_coverage("revision_timestamp"),
            "redirect_flag": field_coverage("redirect"),
        },
        "infobox_templates": {
            "definitions": [item["title"] for item in infoboxes],
            "aliases": [
                {"title": item["title"], "target": item.get("redirect_target")} for item in aliases
            ],
            "category_members_that_are_not_infoboxes": category_only,
            "pages_invoking_an_infobox": invoked_pages,
            "invocations_without_expanded_payload": missing_expansion,
        },
        "template_dependencies": {
            "stored_templates": len(templates),
            "dependency_templates": [item["title"] for item in dependencies],
            "stored_modules": len(modules),
            "modules_required_by_infoboxes": [item["title"] for item in modules if item.get("required_by_infobox")],
            "unresolved_template_calls": sorted(unknown_templates),
        },
        "documentation": {
            "doc_subpages": [item["title"] for item in docs],
            "templates_with_templatedata_params": templatedata_pages,
            "infoboxes_without_doc_subpage_noinclude_or_templatedata": infobox_without_doc,
        },
        "media": {
            "records": len(media),
            "with_original_url": media_with_url,
            "missing_or_without_url": media_missing[:40],
            "missing_count": len(media_missing),
        },
        "issues": issues,
        "malformed_source": [issue for issue in issues if issue.get("type") == "malformed_source"],
        "api_requests": meta.get("api_requests"),
        "values_fabricated": False,
        "further_api_required_for_offline_processing": not offline_ready,
        "offline_processing_note": (
            "This snapshot stores original wikitext, the rendered portable-infobox payload "
            "(including defaults and values produced by other templates), template and module "
            "sources, TemplateData, canonical URLs, language-link titles and URLs, interwiki "
            "links, external links, and original file URLs. Reading those values does not "
            "require another MediaWiki request. The bodies of the linked Polish Fandom pages "
            "and of English Wikipedia pages were not copied; their titles and URLs were. "
            "MusicBrainz is a separate extraction."
            if offline_ready
            else "The snapshot is missing a required field or an expanded infobox, so those records still need an API read."
        ),
    }


def complete_wiki(name: str, delay_s: float) -> dict[str, Any]:
    wiki = WIKIS[name]
    out_dir = DATA_DIR / name
    out_dir.mkdir(parents=True, exist_ok=True)
    pages_path = out_dir / "pages.jsonl"
    client = MediaWikiClient(wiki["api"], delay_s=delay_s)
    retrieved_at = now_iso()
    print(f"[{name}] reading siteinfo", flush=True)
    info = client.siteinfo()
    general = info["general"]
    statistics = info["statistics"]
    namespaces = []
    for key, value in sorted(info["namespaces"].items(), key=lambda item: int(item[0])):
        value = dict(value)
        value["id"] = int(key)
        namespaces.append(value)

    pages = load_pages(pages_path)
    original_wikitext = {page["pageid"]: page.get("wikitext") for page in pages if page.get("pageid") is not None}
    by_id = {page["pageid"]: page for page in pages}
    issues: list[dict[str, Any]] = []

    content_counts: dict[str, int] = {}
    downloaded_counts: dict[str, int] = {}
    for namespace in namespaces:
        role, note, download = namespace_note(namespace)
        namespace["role"] = role
        namespace["note"] = note
        if download and role == "content":
            live_pages = client.list_pages(namespace["id"])
            namespace["page_count"] = len(live_pages)
            namespace["pages_probe"] = "counted"
            content_counts[str(namespace["id"])] = len(live_pages)
            for live in live_pages:
                existing = by_id.get(live["pageid"])
                if existing is None:
                    print(f"[{name}] new content page {live['title']}", flush=True)
                    record = new_page_record(client, wiki, live["title"], live["ns"], live.get("pageid"))
                    pages.append(record)
                    by_id[record["pageid"]] = record
                elif existing.get("title") != live["title"]:
                    issues.append(
                        {
                            "type": "renamed",
                            "pageid": live["pageid"],
                            "stored_title": existing.get("title"),
                            "live_title": live["title"],
                        }
                    )
                    existing["title"] = live["title"]
            live_ids = {page["pageid"] for page in live_pages}
            for page in pages:
                if page.get("ns") == namespace["id"] and page.get("pageid") not in live_ids:
                    issues.append({"type": "not_in_live_inventory", "title": page.get("title"), "pageid": page.get("pageid")})
        elif download:
            namespace["pages_probe"] = "counted_later"
        else:
            if namespace["id"] < 0:
                namespace["pages_probe"] = "virtual"
                continue
            if (namespace.get("canonical") or "").lower() == "file":
                namespace["page_count"] = statistics.get("images")
                namespace["pages_probe"] = "statistics.images"
                continue
            probe = client.query(list="allpages", apnamespace=namespace["id"], aplimit=1)
            empty = not probe.get("query", {}).get("allpages")
            namespace["pages_probe"] = "empty" if empty else "nonempty"
            namespace["downloaded"] = False
        namespace["downloaded"] = download and role == "content"

    pending = [page for page in pages if needs_metadata(page)]
    print(f"[{name}] metadata for {len(pending)} pages", flush=True)
    metadata_props = dict(
        prop="info|revisions|langlinks|iwlinks|pageprops|pageimages",
        inprop="url",
        rvprop="ids|timestamp|size|contentmodel",
        llprop="url|langname|autonym",
        lllimit="max",
        iwprop="url",
        iwlimit="max",
        piprop="original|thumbnail|name",
        pithumbsize=300,
    )
    for index, batch in enumerate(chunks([page["pageid"] for page in pending if page.get("pageid")], 8), start=1):
        fetched = query_ids_resilient(client, batch, issues, **metadata_props)
        for pageid in batch:
            record = by_id.get(pageid)
            page = fetched.get(pageid)
            if record is None or api_page_missing(page):
                issues.append({"type": "metadata_unavailable", "pageid": pageid, "title": None if record is None else record.get("title")})
                continue
            apply_metadata(record, page, retrieved_at)
            maybe_refresh_wikitext(client, record)
        if index % 5 == 0:
            save_pages(pages_path, pages, original_wikitext)
            print(f"[{name}] metadata batches {index}", flush=True)
    save_pages(pages_path, pages, original_wikitext)

    ext_pending = [page["pageid"] for page in pages if "extlinks" not in page and page.get("pageid")]
    print(f"[{name}] extlinks for {len(ext_pending)} pages", flush=True)
    for batch in chunks(ext_pending, 12):
        fetched = query_by_ids(client, batch, 12, prop="extlinks", ellimit="max")
        for pageid in batch:
            record = by_id[pageid]
            page = fetched.get(pageid)
            if page is None:
                issues.append({"type": "extlinks_unavailable", "title": record.get("title")})
                continue
            apply_extlinks(record, page, retrieved_at)
    save_pages(pages_path, pages, original_wikitext)

    link_pending = [page["pageid"] for page in pages if "links_checked_at" not in page and page.get("pageid")]
    print(f"[{name}] verifying links and categories for {len(link_pending)} pages", flush=True)
    for batch in chunks(link_pending, 10):
        fetched = query_by_ids(
            client,
            batch,
            10,
            prop="links|categories",
            pllimit="max",
            cllimit="max",
        )
        for pageid in batch:
            record = by_id[pageid]
            page = fetched.get(pageid)
            if page is None:
                issues.append({"type": "links_unavailable", "title": record.get("title")})
                continue
            verify_links(record, page, retrieved_at, issues)
    save_pages(pages_path, pages, original_wikitext)

    print(f"[{name}] templates", flush=True)
    template_pages = client.list_pages(10)
    template_path = out_dir / "templates.jsonl"
    stored_templates = {item["title"]: item for item in load_jsonl(template_path)}
    titles = [page["title"] for page in template_pages]
    fetched_templates = query_by_titles(
        client,
        titles,
        12,
        prop="revisions|info",
        rvprop="ids|timestamp|size|content",
        rvslots="main",
        inprop="url",
    )
    fetched_templates_by_key = {title_key(title): page for title, page in fetched_templates.items()}
    templates: list[dict[str, Any]] = []
    for listed in template_pages:
        page = fetched_templates.get(listed["title"]) or fetched_templates_by_key.get(title_key(listed["title"]))
        previous = stored_templates.get(listed["title"])
        if api_page_missing(page):
            issues.append({"type": "template_unavailable", "title": listed["title"]})
            if previous:
                templates.append(previous)
            continue
        revision = (page.get("revisions") or [None])[0] or {}
        text = slot_wikitext(page)
        if not text and previous and previous.get("wikitext") and previous.get("revid") == revision.get("revid"):
            text = previous["wikitext"]
        if not text and previous and previous.get("wikitext"):
            text = previous["wikitext"]
            issues.append({"type": "template_body_kept", "title": listed["title"], "detail": "Live response had no wikitext; stored body kept."})
        templates.append(
            {
                "title": listed["title"],
                "pageid": listed.get("pageid"),
                "ns": 10,
                "url": page.get("fullurl"),
                "revid": revision.get("revid"),
                "revision_timestamp": revision.get("timestamp"),
                "revision_size": revision.get("size"),
                "wikitext": text,
                "missing": False,
            }
        )
    category_names: list[str] = []
    for data in client.query_all(list="allcategories", aclimit="max"):
        for category in data.get("query", {}).get("allcategories", []):
            label = category.get("*") or ""
            if re.search(r"infobox", label, re.I):
                category_names.append(label)
    category_members: set[str] = set()
    for label in category_names:
        for data in client.query_all(list="categorymembers", cmtitle=f"Category:{label}", cmlimit="max", cmtype="page|subcat"):
            for member in data.get("query", {}).get("categorymembers", []):
                if str(member.get("title", "")).startswith("Template:"):
                    category_members.add(member["title"])
    classify_templates(templates, category_members)

    template_titles = [item["title"] for item in templates]
    templatedata_by_title: dict[str, Any] = {}
    for batch in chunks(template_titles, 20):
        try:
            data = client.get(action="templatedata", titles="|".join(batch), includeMissingTitles=1)
        except RuntimeError as exc:
            issues.append({"type": "templatedata_error", "detail": str(exc), "titles": batch[:5]})
            continue
        for page in (data.get("pages") or {}).values():
            if not isinstance(page, dict):
                continue
            title = page.get("title")
            if title:
                templatedata_by_title[title] = None if page.get("notfound") else {
                    "description": page.get("description"),
                    "params": page.get("params") or {},
                    "paramOrder": page.get("paramOrder"),
                    "format": page.get("format"),
                    "maps": page.get("maps"),
                }
    for item in templates:
        if item["title"] in templatedata_by_title:
            item["templatedata"] = templatedata_by_title[item["title"]]
        elif "templatedata" not in item:
            item["templatedata"] = None
    atomic_jsonl(template_path, templates)

    print(f"[{name}] modules", flush=True)
    module_pages = client.list_pages(828)
    module_path = out_dir / "modules.jsonl"
    previous_modules = {item["title"]: item for item in load_jsonl(module_path)}
    fetched_modules = query_by_titles(
        client,
        [page["title"] for page in module_pages],
        10,
        prop="revisions|info",
        rvprop="ids|timestamp|size|content",
        rvslots="main",
        inprop="url",
    ) if module_pages else {}
    fetched_modules_by_key = {page_key(title): page for title, page in fetched_modules.items()}
    modules: list[dict[str, Any]] = []
    for listed in module_pages:
        page = fetched_modules.get(listed["title"]) or fetched_modules_by_key.get(page_key(listed["title"]))
        previous = previous_modules.get(listed["title"])
        if api_page_missing(page):
            issues.append({"type": "module_unavailable", "title": listed["title"]})
            if previous:
                modules.append(previous)
            continue
        revision = (page.get("revisions") or [None])[0] or {}
        text = slot_wikitext(page) or (previous or {}).get("wikitext") or ""
        modules.append(
            {
                "title": listed["title"],
                "pageid": listed.get("pageid"),
                "ns": 828,
                "url": page.get("fullurl"),
                "revid": revision.get("revid"),
                "revision_timestamp": revision.get("timestamp"),
                "wikitext": text,
            }
        )
    module_required(modules, templates)
    atomic_jsonl(module_path, modules)

    print(f"[{name}] media", flush=True)
    media_path = out_dir / "media.jsonl"
    media_by_key = {file_key(item["title"]): item for item in load_jsonl(media_path) if item.get("title")}
    wanted: list[str] = []
    seen_files: set[str] = set()
    for name_ in referenced_media(pages, templates):
        if not usable_filename(name_):
            continue
        identity = file_key(name_)
        if identity in seen_files:
            continue
        seen_files.add(identity)
        wanted.append(identity)
    print(f"[{name}] imageinfo for {len(wanted)} referenced files", flush=True)
    media = repair_media(client, wanted, media_by_key, media_path, name)

    local_keys = {page_key(page["title"]): page for page in pages}
    for page in pages:
        target = page.get("redirect_target") or redirect_target(page.get("wikitext") or "")
        page["redirect_target"] = target
        page.pop("redirect_target_ns", None)
        page.pop("redirect_target_title", None)
        if not page.get("redirect") and not target:
            page["redirect_resolved"] = None
            continue
        if target and page_key(target) in local_keys:
            page["redirect_resolved"] = "content"
            page["redirect_target_ns"] = local_keys[page_key(target)].get("ns")
        elif target:
            page["redirect_resolved"] = "pending"
        else:
            page["redirect_resolved"] = "unresolved"
            issues.append(unresolved_redirect_issue(None, page, namespaces))
    pending_targets = sorted({page["redirect_target"] for page in pages if page.get("redirect_resolved") == "pending"})
    if pending_targets:
        looked_up = query_by_titles(client, pending_targets, 20, prop="info")
        found_keys = {page_key(title): page for title, page in looked_up.items() if not api_page_missing(page)}
        for page in pages:
            if page.get("redirect_resolved") != "pending":
                continue
            found = found_keys.get(page_key(page["redirect_target"]))
            if found and not api_page_missing(found):
                page["redirect_resolved"] = "outside_content_namespace"
                page["redirect_target_ns"] = found.get("ns")
                page["redirect_target_title"] = found.get("title")
            else:
                page["redirect_resolved"] = "unresolved"
                page.pop("redirect_target_ns", None)
                page.pop("redirect_target_title", None)
                issues.append(
                    unresolved_redirect_issue(client, page, namespaces)
                )
    issues.extend(malformed_issues(pages))
    save_pages(pages_path, pages, original_wikitext)

    for namespace in namespaces:
        if namespace.get("role") == "template":
            namespace["page_count"] = len(template_pages)
            namespace["downloaded"] = True
        elif namespace.get("role") == "module":
            namespace["page_count"] = len(module_pages)
            namespace["downloaded"] = True
        elif namespace.get("role") == "category":
            namespace["page_count"] = namespace.get("page_count")
    downloaded_by_namespace: dict[str, int] = {}
    for page in pages:
        downloaded_by_namespace[str(page.get("ns"))] = downloaded_by_namespace.get(str(page.get("ns")), 0) + 1

    meta = {
        "wiki": name,
        "host": wiki["host"],
        "api": wiki["api"],
        "base": wiki["base"],
        "user_agent": USER_AGENT,
        "extracted_at": retrieved_at,
        "content_language": general.get("lang"),
        "generator": general.get("generator"),
        "site_statistics": statistics,
        "live_inventory": {
            "articles": statistics.get("articles"),
            "pages": statistics.get("pages"),
            "images": statistics.get("images"),
            "content_namespace_counts": content_counts,
        },
        "downloaded_by_namespace": downloaded_by_namespace,
        "namespaces": [
            {
                "id": namespace["id"],
                "canonical": namespace.get("canonical") or "",
                "local": namespace.get("*") or "",
                "content": "content" in namespace,
                "role": namespace.get("role"),
                "note": namespace.get("note"),
                "page_count": namespace.get("page_count"),
                "pages_probe": namespace.get("pages_probe"),
                "downloaded": bool(namespace.get("downloaded")),
            }
            for namespace in namespaces
        ],
        "infobox_categories": category_names,
        "api_requests": client.requests,
        "main_namespace_pages": content_counts.get("0"),
    }
    audit = build_audit(name, meta, pages, templates, modules, media, issues)
    meta["audit_summary"] = {
        "pages": audit["downloaded_pages"],
        "redirects": audit["redirects"]["pages"],
        "unresolved_redirects": len(audit["redirects"]["unresolved"]),
        "infobox_definitions": len(audit["infobox_templates"]["definitions"]),
        "further_api_required_for_offline_processing": audit["further_api_required_for_offline_processing"],
    }
    atomic_json(out_dir / "meta.json", meta)
    atomic_json(out_dir / "namespaces.json", meta["namespaces"])
    atomic_json(out_dir / "issues.json", issues)
    atomic_json(out_dir / "audit.json", audit)
    atomic_json(
        out_dir / "index.json",
        [{"pageid": page["pageid"], "ns": page["ns"], "title": page["title"]} for page in pages],
    )
    print(
        f"[{name}] pages={audit['downloaded_pages']} infoboxes={len(audit['infobox_templates']['definitions'])} "
        f"media={audit['media']['with_original_url']}/{audit['media']['records']} "
        f"offline_ready={not audit['further_api_required_for_offline_processing']}",
        flush=True,
    )
    return audit


def repair_media(
    client: MediaWikiClient,
    wanted: list[str],
    media_by_key: dict[str, dict[str, Any]],
    media_path: Path,
    wiki_name: str,
) -> list[dict[str, Any]]:
    pending = [
        title
        for title in wanted
        if not (media_by_key.get(title) or {}).get("url") and not (media_by_key.get(title) or {}).get("missing")
    ]
    for index, batch in enumerate(chunks(pending, 20), start=1):
        data = client.query(titles="|".join(batch), prop="imageinfo", iiprop="url|size|mime|sha1")
        returned_pages = list(data.get("query", {}).get("pages", {}).values())
        if data.get("continue"):
            returned_pages = []
            for title in batch:
                single = client.query(titles=title, prop="imageinfo", iiprop="url|size|mime|sha1")
                returned_pages.extend(single.get("query", {}).get("pages", {}).values())
        seen: set[str] = set()
        for page in returned_pages:
            key = file_key(page.get("title") or "")
            seen.add(key)
            info = (page.get("imageinfo") or [None])[0]
            if "missing" in page or not info or not info.get("url"):
                media_by_key[key] = {
                    "title": page.get("title") or key,
                    "pageid": page.get("pageid"),
                    "missing": True,
                    "url": None,
                }
                continue
            media_by_key[key] = {
                "title": page.get("title") or key,
                "pageid": page.get("pageid"),
                "missing": False,
                "url": info.get("url"),
                "descriptionurl": info.get("descriptionurl"),
                "mime": info.get("mime"),
                "size": info.get("size"),
                "width": info.get("width"),
                "height": info.get("height"),
                "sha1": info.get("sha1"),
            }
        for title in batch:
            key = file_key(title)
            if key not in seen:
                media_by_key[key] = {"title": title, "missing": True, "url": None, "detail": "not returned"}
        if index % 10 == 0:
            print(f"[{wiki_name}] media batches {index}/{max(1, (len(pending) + 19) // 20)}", flush=True)
    ordered = []
    seen_out: set[str] = set()
    for title in wanted:
        key = file_key(title)
        item = media_by_key.get(key)
        if item and key not in seen_out:
            ordered.append(item)
            seen_out.add(key)
    atomic_jsonl(media_path, ordered)
    return ordered


def main_entry(names: list[str], delay_s: float) -> None:
    audits = []
    for name in names:
        audits.append(complete_wiki(name, delay_s))
    atomic_json(DATA_DIR / "audit.json", {"generated_at": now_iso(), "wikis": audits})
