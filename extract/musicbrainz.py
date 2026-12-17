from __future__ import annotations

import argparse
import re
import time
import unicodedata
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Any

import mwparserfromhell
import requests

from .store import atomic_json, atomic_jsonl, load_jsonl
from .wikis import USER_AGENT, WIKIS

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
OUT_DIR = RAW_DIR / "musicbrainz"
API = "https://musicbrainz.org/ws/2"
MATCH_VERSION = 2

ARTIST_TEMPLATES = {
    "artist",
    "band",
    "ayanakamurainfobox",
    "infobox artist",
    "infobox person",
    "infobox members",
    "infobox member",
}
ALBUM_TEMPLATES = {
    "studio album",
    "live album",
    "video album",
    "demo album",
    "infobox album",
}
SONG_TEMPLATES = {
    "song",
    "single",
    "song/single",
    "infobox song",
    "infobox single",
    "infobox single/song",
}
CREDIT_KEYS = (
    "mainartist1",
    "mainartist2",
    "mainartist3",
    "mainartist4",
    "mainartist5",
    "artist",
    "artist1",
    "featured",
    "featured_artist",
    "featartist1",
)
PERSON_KEYS = (
    "name full en",
    "name full ko",
    "birth_name",
    "birth name",
    "name",
    "title",
    "title1",
    "stage name",
    "name english",
    "other names",
    "korean",
    "name hangul",
    "name thai",
)
TITLE_KEYS = ("title1", "name", "title", "article_name")
AUXILIARY_TAILS = {
    "gallery",
    "videos",
    "video",
    "quotes",
    "trivia",
    "discography",
    "filmography",
    "solo stage",
}
PUNCT_MAP = str.maketrans(
    {
        "’": "'",
        "‘": "'",
        "ʼ": "'",
        "ʻ": "'",
        "´": "'",
        "`": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "«": '"',
        "»": '"',
        "‐": "-",
        "‑": "-",
        "‒": "-",
        "–": "-",
        "—": "-",
        "―": "-",
        "−": "-",
    }
)
TAG_RE = re.compile(r"<[^>]+>")
DISAMBIG_RE = re.compile(
    r"\s*\((?:[^)]*\b(?:album|song|single|ep|singer|artist|band|group|musician|rapper|"
    r"dvd|video|edition|release|mixtape|soundtrack)\b[^)]*)\)\s*$",
    re.I,
)
MB_LINK_RE = re.compile(
    r"https?://(?:www\.)?musicbrainz\.org/(artist|release-group|release|recording)/"
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
    re.I,
)
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
RECORDING_LABELS = ("remix", "live", "cover", "instrumental", "karaoke", "acoustic", "demo")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_text(value: Any) -> str:
    text = re.sub(r"(?i)<br\s*/?>", ", ", str(value or ""))
    text = TAG_RE.sub(" ", unescape(text))
    text = text.translate(PUNCT_MAP)
    return re.sub(r"\s+", " ", text).strip()


def search_name(value: Any) -> str:
    text = DISAMBIG_RE.sub("", clean_text(value))
    return re.sub(r"\s+", " ", text).strip()


def normalize_name(value: Any) -> str:
    text = search_name(value).casefold().strip(" .")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s*(?:&|and)\s*", " and ", text)


def template_name(value: Any) -> str:
    name = re.sub(r"[_\s]+", " ", str(value or "").strip()).casefold()
    if name.startswith("template:"):
        name = name[len("template:") :]
    return name.strip()


def quote_query(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def year_of(value: Any) -> int | None:
    match = YEAR_RE.search(clean_text(value))
    return int(match.group(0)) if match else None


def auxiliary_page(title: str) -> bool:
    text = (title or "").strip()
    if text.casefold() in {"discography", "list of awards and nominations"}:
        return True
    if "/" in text and text.split("/")[-1].strip().casefold() in AUXILIARY_TAILS:
        return True
    return False


def page_template_names(page: dict[str, Any]) -> set[str]:
    return {template_name(name) for name in (page.get("templates") or [])}


def classify_page(page: dict[str, Any]) -> str | None:
    if page.get("redirect") or auxiliary_page(page.get("title") or ""):
        return None
    names = page_template_names(page)
    if names & ARTIST_TEMPLATES:
        return "artist"
    if names & ALBUM_TEMPLATES:
        return "album"
    if names & SONG_TEMPLATES:
        return "song"
    return None


def kind_templates(kind: str) -> set[str]:
    return {"artist": ARTIST_TEMPLATES, "album": ALBUM_TEMPLATES, "song": SONG_TEMPLATES}[kind]


def parsed_templates(wikitext: str, allowed: set[str]) -> list[Any]:
    try:
        code = mwparserfromhell.parse(wikitext or "")
    except mwparserfromhell.parser.ParserError:
        return []
    found = []
    for template in code.filter_templates():
        if template_name(template.name) in allowed:
            found.append(template)
    return found


def param_map(template: Any) -> dict[str, str]:
    values: dict[str, str] = {}
    for param in template.params:
        key = re.sub(r"\s+", " ", str(param.name).strip()).casefold()
        raw = re.sub(r"(?i)<br\s*/?>", ", ", str(param.value))
        try:
            raw = mwparserfromhell.parse(raw).strip_code(normalize=True, collapse=True)
        except Exception:
            raw = str(param.value)
        value = clean_text(raw)
        if key and value:
            values.setdefault(key, value)
    return values


def expanded_fields(node: Any, found: dict[str, str] | None = None) -> dict[str, str]:
    if found is None:
        found = {}
    if isinstance(node, dict):
        data = node.get("data")
        if isinstance(data, dict) and not isinstance(data.get("value"), (list, dict)):
            source = re.sub(r"\s+", " ", str(data.get("source") or "").strip()).casefold()
            value = clean_text(data.get("value"))
            if source and value:
                found.setdefault(source, value)
        for value in node.values():
            expanded_fields(value, found)
    elif isinstance(node, list):
        for value in node:
            expanded_fields(value, found)
    return found


def merged_fields(page: dict[str, Any], kind: str) -> tuple[dict[str, str], str | None]:
    templates = parsed_templates(page.get("wikitext") or "", kind_templates(kind))
    fields: dict[str, str] = {}
    names = []
    for template in templates:
        names.append(template_name(template.name))
        for key, value in param_map(template).items():
            store_field(fields, key, value)
    for key, value in expanded_fields(page.get("expanded_infobox")).items():
        store_field(fields, key, value)
    return fields, (names[0] if names else None)


def store_field(fields: dict[str, str], key: str, value: str) -> None:
    if not value:
        return
    if key in {"released", "release_date"} and year_of(value) and not year_of(fields.get(key)):
        fields[key] = value
        return
    fields.setdefault(key, value)


def glue_key(value: str) -> str:
    return normalize_name(re.sub(r"\s*(?:&|and)\s*", " ", value, flags=re.I))


def split_credits(value: str, known: dict[str, str] | None = None) -> list[str]:
    text = re.sub(r"\s*\(of [^)]*\)", "", clean_text(value), flags=re.I)
    text = re.sub(r"\s*\([^)]*cover[^)]*\)", "", text, flags=re.I)
    known = known or {}
    if glue_key(text) in known:
        text = known[glue_key(text)]
    parts = re.split(r"\s*(?:,|&|\bfeat\.?\b|\bfeaturing\b)\s*", text, flags=re.I)
    names = []
    seen = set()
    for part in parts:
        part = search_name(part).strip(" .")
        key = normalize_name(part)
        if not part or key in seen:
            continue
        if key in {"various artists", "various", "n/a", "tba", "unknown"}:
            continue
        seen.add(key)
        names.append(part)
    return names


def is_various(value: str) -> bool:
    return normalize_name(value) in {"various artists", "various"}


def default_credit(wiki: str, template: str | None, fields: dict[str, str]) -> str | None:
    if any(fields.get(key) for key in CREDIT_KEYS if key not in {"featured", "featured_artist", "featartist1"}):
        return None
    if wiki == "shaniapedia" and template in {"studio album", "live album", "video album", "demo album", "song", "single", "song/single"}:
        return "Shania Twain"
    if wiki == "aya_nakamura" and template in {"infobox album", "infobox single/song"}:
        return "Aya Nakamura"
    return None


def credited_artists(
    wiki: str,
    template: str | None,
    fields: dict[str, str],
    known: dict[str, str] | None = None,
) -> tuple[list[str], bool]:
    main_keys = tuple(key for key in CREDIT_KEYS if key not in {"featured", "featured_artist", "featartist1"})
    feat_keys = ("featured", "featured_artist", "featartist1")
    raw_values = [fields[key] for key in (*main_keys, *feat_keys) if fields.get(key)]
    if any(is_various(value) for value in raw_values):
        return [], True
    main_names = []
    feat_names = []
    for key in main_keys:
        if fields.get(key):
            main_names.extend(split_credits(fields[key], known))
    for key in feat_keys:
        if fields.get(key):
            feat_names.extend(split_credits(fields[key], known))
    if not main_names:
        fallback = default_credit(wiki, template, fields)
        if fallback:
            main_names = [fallback]
    names = []
    seen = set()
    for name in [*main_names, *feat_names]:
        key = normalize_name(name)
        if key not in seen:
            seen.add(key)
            names.append(name)
    return names, False


def release_kind(template: str | None, fields: dict[str, str]) -> str | None:
    text = normalize_name(fields.get("type") or "")
    if template == "video album" or "video" in text:
        return "video"
    if template == "demo album" or "demo" in text:
        return "demo"
    if template == "live album" or text.startswith("live"):
        return "live"
    if "compilation" in text:
        return "compilation"
    if "extended play" in text or text in {"ep", "e.p."}:
        return "ep"
    if "single" in text:
        return "single"
    if template == "studio album" or "studio" in text:
        return "album"
    if template in ALBUM_TEMPLATES and not text:
        return None
    if template in ALBUM_TEMPLATES:
        return "album"
    return None


def work_title(page: dict[str, Any], fields: dict[str, str]) -> str:
    for key in TITLE_KEYS:
        if fields.get(key):
            return search_name(fields[key])
    return search_name(page.get("title") or "")


def alternate_titles(fields: dict[str, str], primary: str) -> list[str]:
    found = []
    seen = {normalize_name(primary)}
    for key in ("original title", "alternate title"):
        for part in re.split(r"\s*(?:,|;|\|)\s*", fields.get(key) or ""):
            title = search_name(part)
            key_name = normalize_name(title)
            if title and key_name not in seen:
                seen.add(key_name)
                found.append(title)
    return found[:2]


def script_of(char: str) -> str:
    code = ord(char)
    if 0xAC00 <= code <= 0xD7AF:
        return "hangul"
    if 0x3040 <= code <= 0x30FF:
        return "kana"
    if 0x4E00 <= code <= 0x9FFF:
        return "han"
    if 0x0E00 <= code <= 0x0E7F:
        return "thai"
    if char.isascii() and char.isalpha():
        return "latin"
    return "other"


def split_name_pieces(value: str) -> list[str]:
    pieces = []
    buffer = ""
    current = None
    for char in value:
        if char in ",;/":
            if buffer.strip():
                pieces.append(buffer.strip())
            buffer = ""
            current = None
            continue
        kind = script_of(char)
        if buffer and kind not in {current, "other"} and current not in {None, "other"} and not char.isspace():
            if buffer.strip():
                pieces.append(buffer.strip())
            buffer = char
            current = kind
            continue
        buffer += char
        if kind != "other":
            current = kind
    if buffer.strip():
        pieces.append(buffer.strip())
    return pieces


def person_names(page: dict[str, Any], fields: dict[str, str]) -> list[str]:
    raw = [fields[key] for key in PERSON_KEYS if fields.get(key)]
    raw.append(page.get("title") or "")
    names = []
    seen = set()
    for value in raw:
        plain = re.sub(r"\s*\([^)]*\)", " ", value)
        for part in split_name_pieces(plain):
            name = search_name(part)
            key = normalize_name(name)
            if len(name) < 2 or key in seen or key in {"lisa's mother", "tba"}:
                continue
            if re.search(r"\d|\||px\b|link=", name, re.I):
                continue
            seen.add(key)
            names.append(name)
    title = search_name(page.get("title") or "")
    long_names = [name for name in names if " " in name and normalize_name(name) != normalize_name(title)]
    latin_long = [name for name in long_names if any("A" <= char <= "z" and char.isalpha() for char in name)]
    other_names = [name for name in names if name not in latin_long]
    ordered = []
    for name in [*latin_long, title, *other_names]:
        if name and name not in ordered:
            ordered.append(name)
    return ordered[:4]


def association_text(fields: dict[str, str]) -> str:
    return clean_text(" ".join(fields.get(key) or "" for key in ("associated", "association", "associations")))


def recording_label(title: str, fields: dict[str, str]) -> str:
    blob = normalize_name(f"{title} {fields.get('type') or ''}")
    for label in RECORDING_LABELS:
        if label in blob:
            return label
    return "studio"


def known_artist_names() -> dict[str, str]:
    known = {}
    for wiki in WIKIS:
        for page in load_jsonl(RAW_DIR / wiki / "pages.jsonl"):
            if classify_page(page) != "artist":
                continue
            title = search_name(page.get("title") or "")
            if title:
                known[glue_key(title)] = title
    return known


def load_wiki_entities() -> list[dict[str, Any]]:
    known = known_artist_names()
    entities = []
    for wiki in WIKIS:
        for page in load_jsonl(RAW_DIR / wiki / "pages.jsonl"):
            kind = classify_page(page)
            if not kind:
                continue
            fields, template = merged_fields(page, kind)
            artists, various = credited_artists(wiki, template, fields, known) if kind != "artist" else ([], False)
            title = work_title(page, fields) if kind != "artist" else search_name(page.get("title") or "")
            released = fields.get("released") or fields.get("release_date") or ""
            entities.append(
                {
                    "wiki": wiki,
                    "pageid": page.get("pageid"),
                    "title": page.get("title"),
                    "url": page.get("url") or page.get("canonicalurl"),
                    "entity_type": kind,
                    "search_name": title,
                    "alt_titles": alternate_titles(fields, title) if kind == "album" else [],
                    "artist_hint": "various artists" if various else " | ".join(artists),
                    "artists": artists,
                    "various": various,
                    "release_kind": release_kind(template, fields) if kind == "album" else None,
                    "recording_kind": recording_label(page.get("title") or "", fields) if kind == "song" else None,
                    "album_title": search_name(fields.get("album") or fields.get("album 1") or ""),
                    "year": year_of(released),
                    "person_names": person_names(page, fields) if kind == "artist" else [],
                    "association_text": association_text(fields) if kind == "artist" else "",
                    "extlinks": page.get("extlinks") or [],
                }
            )
    albums = {
        (entity["wiki"], normalize_name(entity["search_name"])): entity.get("artists") or []
        for entity in entities
        if entity["entity_type"] == "album" and not entity.get("various")
    }
    for entity in entities:
        if entity["entity_type"] != "song" or entity.get("artists") or entity.get("various"):
            continue
        inherited = albums.get((entity["wiki"], normalize_name(entity.get("album_title") or "")))
        if inherited:
            entity["artists"] = list(inherited)
            entity["artist_hint"] = " | ".join(inherited)
    return entities


class MusicBrainzClient:
    def __init__(self, delay_s: float = 1.1):
        self.delay_s = delay_s
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self._last_request = 0.0
        self.requests = 0

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.delay_s:
            time.sleep(self.delay_s - elapsed)
        self._last_request = time.monotonic()

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        params = dict(params or {})
        params.setdefault("fmt", "json")
        last_error: Exception | None = None
        for attempt in range(6):
            self._throttle()
            try:
                self.requests += 1
                response = self.session.get(f"{API}/{path}", params=params, timeout=(10, 30))
            except requests.RequestException as exc:
                last_error = exc
                time.sleep(2 * (attempt + 1))
                continue
            if response.status_code in {429, 502, 503, 504}:
                last_error = RuntimeError(f"HTTP {response.status_code}")
                retry_after = response.headers.get("Retry-After")
                wait = int(retry_after) if retry_after and retry_after.isdigit() else 2 * (attempt + 1)
                time.sleep(max(wait, 1))
                continue
            if response.status_code >= 400:
                raise RuntimeError(f"HTTP {response.status_code}")
            return response.json()
        raise RuntimeError(f"MusicBrainz request failed: {last_error}")

    def search(self, entity: str, query: str, limit: int = 8) -> list[dict[str, Any]]:
        data = self.get(entity, {"query": query, "limit": limit})
        key = {
            "artist": "artists",
            "release-group": "release-groups",
            "release": "releases",
            "recording": "recordings",
        }[entity]
        return data.get(key) or []

    def lookup(self, entity: str, mbid: str, inc: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if inc:
            params["inc"] = inc
        return self.get(f"{entity}/{mbid}", params)


def entity_label(item: dict[str, Any], entity: str) -> str:
    if entity == "artist":
        return item.get("name") or ""
    return item.get("title") or ""


def alias_names(item: dict[str, Any]) -> list[str]:
    names = [item.get("name") or item.get("title") or ""]
    for alias in item.get("aliases") or []:
        if isinstance(alias, dict):
            names.append(alias.get("name") or "")
        elif isinstance(alias, str):
            names.append(alias)
    return [name for name in names if name]


def name_matches(item: dict[str, Any], query: str) -> bool:
    wanted = normalize_name(query)
    return any(normalize_name(name) == wanted for name in alias_names(item))


def credit_ids(item: dict[str, Any]) -> tuple[list[str], list[str]]:
    names = []
    ids = []
    for part in item.get("artist-credit") or []:
        if not isinstance(part, dict):
            continue
        artist = part.get("artist") or {}
        name = artist.get("name") or part.get("name")
        if name:
            names.append(name)
        if artist.get("id"):
            ids.append(artist["id"])
    return names, ids


def hit_year(item: dict[str, Any]) -> int | None:
    for value in (item.get("first-release-date"), item.get("date")):
        found = year_of(value)
        if found:
            return found
    for release in item.get("releases") or []:
        if isinstance(release, dict):
            found = year_of(release.get("date") or release.get("first-release-date"))
            if found:
                return found
    return None


def year_ok(wanted: int | None, found: int | None) -> bool:
    if wanted is None or found is None:
        return True
    return abs(wanted - found) <= 1


def secondary_types(item: dict[str, Any]) -> set[str]:
    return {str(value).casefold() for value in (item.get("secondary-types") or [])}


def kind_compatible(kind: str | None, item: dict[str, Any]) -> bool:
    if not kind:
        return True
    primary = (item.get("primary-type") or "").casefold()
    extra = secondary_types(item)
    if kind == "single":
        return primary == "single"
    if kind == "ep":
        return primary == "ep"
    if kind == "video":
        return "video" in extra
    if kind == "compilation":
        return primary == "album"
    if kind == "demo":
        return primary == "album"
    if kind in {"album", "live"}:
        return primary == "album" and "video" not in extra
    return True


def prefer_kind(kind: str | None, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if kind == "live":
        live = [hit for hit in hits if "live" in secondary_types(hit)]
        return live or hits
    if kind == "compilation":
        compilations = [hit for hit in hits if "compilation" in secondary_types(hit)]
        return compilations or hits
    if kind == "album":
        plain = [
            hit
            for hit in hits
            if not (secondary_types(hit) & {"compilation", "live", "video", "demo", "interview"})
        ]
        return plain or hits
    return hits


def candidate_row(item: dict[str, Any], entity: str) -> dict[str, Any]:
    return {
        "id": item.get("id"),
        "name": entity_label(item, entity),
        "score": item.get("score"),
        "type": item.get("type") or item.get("primary-type"),
        "disambiguation": item.get("disambiguation"),
        "date": item.get("first-release-date") or item.get("date"),
    }


def linked_id(entity: dict[str, Any]) -> tuple[str, str] | None:
    wanted = {"artist": {"artist"}, "album": {"release-group", "release"}, "song": {"recording"}}[entity["entity_type"]]
    for url in entity.get("extlinks") or []:
        match = MB_LINK_RE.search(url or "")
        if match and match.group(1).lower() in wanted:
            return match.group(1).lower(), match.group(2).lower()
    return None


def member_of(data: dict[str, Any], group_ids: set[str]) -> bool:
    if not group_ids:
        return False
    for relation in data.get("relations") or []:
        target = (relation.get("artist") or {}).get("id")
        rel_type = (relation.get("type") or "").casefold()
        if target in group_ids and "member" in rel_type:
            return True
    return False


def lookup_artist(client: MusicBrainzClient, mbid: str, cache: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if mbid not in cache:
        cache[mbid] = client.lookup("artist", mbid, inc="aliases+artist-rels")
    return cache[mbid]


def evidence_text(hit: dict[str, Any]) -> str:
    parts = [hit.get("name") or "", hit.get("disambiguation") or ""]
    for alias in hit.get("aliases") or []:
        parts.append(alias.get("name") if isinstance(alias, dict) else str(alias))
    return normalize_name(" ".join(parts))


def has_name_evidence(hit: dict[str, Any], names: list[str]) -> bool:
    blob = evidence_text(hit)
    return any(normalize_name(name) in blob for name in names if normalize_name(name))


def odd_case(mb_name: str, query: str) -> bool:
    if mb_name.casefold() != query.casefold():
        return False
    return mb_name not in {query, query.upper(), query.title()}


def exact_artist_hits(
    client: MusicBrainzClient,
    hits: list[dict[str, Any]],
    query: str,
    cache: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    exact = [hit for hit in hits if name_matches(hit, query)]
    if exact:
        return exact
    looked = 0
    for hit in hits:
        if looked >= 2 or (hit.get("score") or 0) < 90 or not hit.get("id"):
            continue
        looked += 1
        full = lookup_artist(client, hit["id"], cache)
        if not name_matches(full, query):
            continue
        merged = dict(hit)
        merged["aliases"] = full.get("aliases") or []
        merged["relations"] = full.get("relations") or []
        merged["disambiguation"] = full.get("disambiguation") or hit.get("disambiguation")
        exact.append(merged)
    return exact


def artist_queries(entity: dict[str, Any]) -> list[str]:
    blob = normalize_name(entity.get("association_text") or "")
    groups = [label for label in ("BLACKPINK", "Shania Twain", "Aya Nakamura") if normalize_name(label) in blob]
    queries = []
    for name in entity.get("person_names") or []:
        quoted = quote_query(name)
        if " " in name:
            queries.append(f'artist:"{quoted}"')
            queries.append(f'alias:"{quoted}"')
        else:
            for group in groups:
                queries.append(f'artist:"{quoted}" AND comment:"{quote_query(group)}"')
            queries.append(f'artist:"{quoted}"')
    unique = []
    for query in queries:
        if query not in unique:
            unique.append(query)
    return unique[:6]


def match_artist(
    client: MusicBrainzClient,
    entity: dict[str, Any],
    groups: dict[str, str],
    cache: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    blob = normalize_name(entity.get("association_text") or "")
    group_ids = {
        mbid
        for name, mbid in groups.items()
        if len(name) >= 3 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", blob)
    }
    long_names = [name for name in entity.get("person_names") or [] if " " in name]
    ambiguous_hits: list[dict[str, Any]] | None = None
    for search_query in artist_queries(entity):
        query = search_query.split('"', 2)[1]
        hits = client.search("artist", search_query, limit=5)
        exact = exact_artist_hits(client, hits, query, cache)
        if len(exact) > 1 and long_names:
            backed = [hit for hit in exact if has_name_evidence(hit, long_names)]
            if len(backed) == 1:
                exact = backed
        if len(exact) > 1 and group_ids:
            members = []
            for hit in exact[:4]:
                if has_name_evidence(hit, ["BLACKPINK", "Shania Twain", "Aya Nakamura"]):
                    members.append(hit)
                    continue
                full = lookup_artist(client, hit["id"], cache)
                if member_of(full, group_ids) or has_name_evidence(full, long_names):
                    members.append(hit)
            if len(members) == 1:
                exact = members
        if len(exact) == 1 and odd_case(exact[0].get("name") or "", query):
            if not has_name_evidence(exact[0], long_names) and not has_name_evidence(exact[0], ["BLACKPINK"]):
                continue
        if len(exact) == 1:
            hit = exact[0]
            return {
                "status": "matched",
                "source": "search",
                "mbid": hit.get("id"),
                "mb_name": hit.get("name"),
                "score": hit.get("score"),
                "candidates": [candidate_row(item, "artist") for item in hits],
            }
        if len(exact) > 1 and ambiguous_hits is None:
            ambiguous_hits = hits
    if ambiguous_hits:
        return {
            "status": "ambiguous",
            "source": "search",
            "mbid": None,
            "mb_name": None,
            "score": None,
            "candidates": [candidate_row(item, "artist") for item in ambiguous_hits],
        }
    return {"status": "unmatched", "source": "search", "mbid": None, "mb_name": None, "score": None, "candidates": []}


def artist_on_hit(hit: dict[str, Any], names: list[str], mbid: str | None, various: bool) -> bool:
    credit_names, credit_mbids = credit_ids(hit)
    if various:
        return any(normalize_name(name) in {"various artists", "various"} for name in credit_names)
    if not names and not mbid:
        return True
    if mbid and mbid in credit_mbids:
        return True
    wanted = {normalize_name(name) for name in names}
    return bool(wanted & {normalize_name(name) for name in credit_names})


def recording_blob(hit: dict[str, Any]) -> str:
    return normalize_name(f"{hit.get('title') or ''} {hit.get('disambiguation') or ''}")


def filter_recordings(hits: list[dict[str, Any]], entity: dict[str, Any]) -> list[dict[str, Any]]:
    wanted = entity.get("recording_kind") or "studio"
    labeled = []
    for hit in hits:
        blob = recording_blob(hit)
        label = "studio"
        for name in RECORDING_LABELS:
            if name in blob:
                label = name
                break
        labeled.append((label, hit))
    same = [hit for label, hit in labeled if label == wanted]
    if same:
        return same
    if wanted == "studio":
        return []
    return [hit for _, hit in labeled]


def album_on_recording(hit: dict[str, Any], album: str) -> bool:
    if not album:
        return False
    wanted = normalize_name(album)
    for release in hit.get("releases") or []:
        if isinstance(release, dict) and normalize_name(release.get("title") or "") == wanted:
            return True
    return False


SCRIPT_RE = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af\u3040-\u30ff\u4e00-\u9fff]")
VERSION_NOTE_RE = re.compile(
    r"\b(?:ver(?:sion)?|remix|mix|live|edit|english|japanese|korean|instrumental|inst)\b",
    re.I,
)


def loose_title(value: str) -> str:
    text = normalize_name(value)
    text = re.sub(r"[-‐‑‒–—―−]+", " ", text)
    text = re.sub(r"[!?.,:;]", " ", text)
    text = re.sub(r"[()]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def title_core(value: str) -> tuple[str, bool, bool]:
    loose = loose_title(value)
    japanese = bool(re.search(r"\b(?:japanese|jp)\b", loose))
    remix = "remix" in loose
    core = re.sub(r"\b(?:japanese|jp|ver|version|remix)\b", " ", loose)
    return re.sub(r"\s+", " ", core).strip(), japanese, remix


def title_forms(value: str) -> tuple[set[str], bool, bool]:
    core, japanese, remix = title_core(value)
    forms = {core} if core else set()
    outside = re.sub(r"\([^)]*\)", " ", str(value))
    for inner in re.findall(r"\(([^)]*)\)", str(value)):
        if VERSION_NOTE_RE.search(inner):
            continue
        if bool(SCRIPT_RE.search(inner)) == bool(SCRIPT_RE.search(outside)):
            continue
        alias, _, _ = title_core(inner)
        if alias:
            forms.add(alias)
    return forms, japanese, remix


def titles_match(left: str, right: str) -> bool:
    left_forms, left_jp, left_remix = title_forms(left)
    right_forms, right_jp, right_remix = title_forms(right)
    if left_jp != right_jp or left_remix != right_remix:
        return False
    return bool(left_forms & right_forms)


def extra_query_titles(title: str) -> list[str]:
    extras = []
    spaced = re.sub(r"\s+-\s+", " ", title)
    spaced = re.sub(r"\s+", " ", spaced).strip()
    if spaced.casefold() != title.casefold():
        extras.append(spaced)
    stripped = re.sub(r"\s*\([^)]*\b(?:ver(?:sion)?|remix|mix|live|edit)\b[^)]*\)", " ", title, flags=re.I)
    stripped = re.sub(r"\s+", " ", stripped).strip(" -")
    if stripped and stripped.casefold() != title.casefold():
        extras.append(stripped)
    stem = re.sub(r"\s*\([^)]*\)\s*$", "", stripped or title).strip()
    if stem and stem.casefold() not in {title.casefold(), *(item.casefold() for item in extras)}:
        extras.append(stem)
    return extras


def work_queries(entity: dict[str, Any]) -> list[tuple[str, str]]:
    pairs = []
    seen = set()
    for title in [entity.get("search_name"), *(entity.get("alt_titles") or [])]:
        if not title:
            continue
        for search_title in [title, *extra_query_titles(title)]:
            key = normalize_name(search_title)
            if not key or key in seen:
                continue
            seen.add(key)
            pairs.append((search_title, title))
    return pairs


def narrow_recordings(hits: list[dict[str, Any]], entity: dict[str, Any]) -> list[dict[str, Any]]:
    hits = filter_recordings(hits, entity)
    title_blob = normalize_name(entity.get("query") or "")
    title_has_version = bool(re.search(r"\b(?:ver|version)\b", title_blob))
    quiet = []
    for hit in hits:
        disambiguation = normalize_name(hit.get("disambiguation") or "")
        if any(word in disambiguation for word in ("atmos", "dolby", "remaster", "extended", "radio edit")):
            continue
        if not title_has_version and "version" in disambiguation:
            continue
        quiet.append(hit)
    pool = quiet or hits
    if len(pool) == 1:
        return pool
    year = entity.get("year")
    if year:
        exact = [hit for hit in pool if hit_year(hit) == year]
        if len(exact) == 1:
            return exact
    return pool


def comparable_name(hit: dict[str, Any], mb_type: str) -> str:
    name = entity_label(hit, mb_type)
    if mb_type != "recording":
        return name
    disambiguation = hit.get("disambiguation") or ""
    if re.search(r"\bjapanese version\b|\bjp ver\b", disambiguation, re.I) and not re.search(r"\bjapanese\b|\bjp\b", loose_title(name)):
        name = f"{name} (Japanese ver.)"
    elif disambiguation and not re.search(
        r"\b(?:live|mix|atmos|dolby|remaster|explicit|clean|version|ver|edit|intro|karaoke|instrumental|demo|cover|acoustic)\b",
        disambiguation,
        re.I,
    ):
        name = f"{name} ({disambiguation})"
    return name


def live_title_match(left: str, right: str) -> bool:
    def words(value: str) -> list[str]:
        return [word for word in loose_title(value).split() if word]

    wiki_words = words(left)
    mb_words = words(right)
    if not wiki_words or wiki_words == mb_words:
        return False
    if mb_words.count("live") != wiki_words.count("live") + 1:
        return False
    trimmed = list(mb_words)
    trimmed.remove("live")
    return trimmed == wiki_words


def match_labels(entity: dict[str, Any]) -> list[str]:
    labels = [entity.get("query") or ""]
    page_title = search_name(entity.get("title") or "")
    if page_title and normalize_name(page_title) != normalize_name(labels[0]):
        labels.append(page_title)
    return [label for label in labels if label]


def choose_hits(hits: list[dict[str, Any]], entity: dict[str, Any], mb_type: str) -> list[dict[str, Any]]:
    names = entity.get("artists") or []
    mbid = entity.get("artist_mbid")
    labels = match_labels(entity)
    chosen = [
        hit
        for hit in hits
        if any(titles_match(label, comparable_name(hit, mb_type)) for label in labels)
        and artist_on_hit(hit, names, mbid, entity.get("various"))
        and year_ok(entity.get("year"), hit_year(hit))
    ]
    if mb_type == "release-group":
        kind = entity.get("release_kind")
        typed = [hit for hit in chosen if kind_compatible(kind, hit)]
        if typed:
            chosen = prefer_kind(kind, typed)
        elif kind == "video" and len(chosen) == 1:
            chosen = chosen
        elif kind in {"album", "compilation", "demo", "live"}:
            albums = [hit for hit in chosen if (hit.get("primary-type") or "").casefold() in {"album", "ep"}]
            types = {(hit.get("primary-type") or "").casefold() for hit in albums}
            chosen = prefer_kind(kind, albums) if len(types) == 1 else []
        elif kind:
            families: dict[str, list[dict[str, Any]]] = {}
            for hit in chosen:
                families.setdefault((hit.get("primary-type") or "").casefold(), []).append(hit)
            chosen = prefer_kind(kind, next(iter(families.values()))) if len(families) == 1 else []
        if not chosen and kind in {"live", "video"}:
            compatible = [
                hit
                for hit in hits
                if live_title_match(entity.get("query") or "", entity_label(hit, mb_type))
                and artist_on_hit(hit, names, mbid, entity.get("various"))
                and year_ok(entity.get("year"), hit_year(hit))
            ]
            if len(compatible) == 1:
                chosen = compatible
    if mb_type == "recording":
        chosen = narrow_recordings(chosen, entity)
        album = entity.get("album_title") or ""
        on_album = [hit for hit in chosen if album_on_recording(hit, album)]
        if on_album:
            chosen = on_album
    return chosen


def match_work(client: MusicBrainzClient, entity: dict[str, Any]) -> dict[str, Any]:
    mb_type = "release-group" if entity["entity_type"] == "album" else "recording"
    last_hits: list[dict[str, Any]] = []
    unconstrained = not entity.get("artists") and not entity.get("artist_mbid") and not entity.get("various")
    for search_title, compare_title in work_queries(entity):
        probe = dict(entity)
        probe["query"] = compare_title
        mbid = entity.get("artist_mbid")
        artist_name = entity.get("artist_query")
        if entity.get("various"):
            query = f'{mb_type.replace("release-group", "releasegroup")}:"{quote_query(search_title)}"'
            if mb_type == "recording":
                query = f'recording:"{quote_query(search_title)}"'
        elif mb_type == "release-group":
            query = f'releasegroup:"{quote_query(search_title)}"'
            if mbid:
                query += f" AND arid:{mbid}"
            elif artist_name:
                query += f' AND artist:"{quote_query(artist_name)}"'
        else:
            query = f'recording:"{quote_query(search_title)}"'
            if mbid:
                query += f" AND arid:{mbid}"
            elif artist_name:
                query += f' AND artist:"{quote_query(artist_name)}"'
            if entity.get("recording_kind") == "remix" and "remix" not in search_title.casefold():
                query += " AND remix"
        hits = client.search(mb_type, query, limit=8)
        last_hits = hits
        chosen = choose_hits(hits, probe, mb_type)
        if unconstrained and len(chosen) != 1:
            chosen = []
        if len(chosen) == 1:
            hit = chosen[0]
            return {
                "status": "matched",
                "source": "search",
                "mb_type": mb_type,
                "mbid": hit.get("id"),
                "mb_name": entity_label(hit, mb_type),
                "score": hit.get("score"),
                "candidates": [candidate_row(item, mb_type) for item in hits],
            }
        if len(chosen) > 1:
            return {
                "status": "ambiguous",
                "source": "search",
                "mb_type": mb_type,
                "mbid": None,
                "mb_name": None,
                "score": None,
                "candidates": [candidate_row(item, mb_type) for item in hits],
            }
    return {
        "status": "unmatched",
        "source": "search",
        "mb_type": mb_type,
        "mbid": None,
        "mb_name": None,
        "score": None,
        "candidates": [candidate_row(item, mb_type) for item in last_hits],
    }


def match_link(client: MusicBrainzClient, entity: dict[str, Any], linked: tuple[str, str]) -> dict[str, Any]:
    linked_type, mbid = linked
    if linked_type == "release" and entity["entity_type"] == "album":
        release = client.lookup("release", mbid, inc="release-groups")
        group = release.get("release-group") or {}
        return {
            "status": "matched",
            "source": "extlink",
            "mb_type": "release-group",
            "mbid": group.get("id") or mbid,
            "mb_name": group.get("title") or release.get("title"),
            "score": 100,
            "release_mbid": mbid,
            "candidates": [],
        }
    looked = client.lookup(linked_type, mbid)
    mb_type = {"artist": "artist", "album": "release-group", "song": "recording"}[entity["entity_type"]]
    return {
        "status": "matched",
        "source": "extlink",
        "mb_type": linked_type if linked_type != "release" else mb_type,
        "mbid": mbid,
        "mb_name": entity_label(looked, "artist" if linked_type == "artist" else mb_type),
        "score": 100,
        "candidates": [],
    }


def reusable(previous: dict[str, Any] | None, entity: dict[str, Any]) -> bool:
    if not previous or previous.get("match_version") != MATCH_VERSION:
        return False
    if previous.get("status") not in {"matched", "unmatched", "ambiguous"}:
        return False
    if previous.get("status") == "matched" and not previous.get("mbid"):
        return False
    return (
        previous.get("entity_type") == entity.get("entity_type")
        and previous.get("query") == entity.get("search_name")
        and (previous.get("artist_hint") or "") == (entity.get("artist_hint") or "")
        and previous.get("release_kind") == entity.get("release_kind")
        and previous.get("year") == entity.get("year")
    )


def blank_match(entity: dict[str, Any]) -> dict[str, Any]:
    mb_type = {"artist": "artist", "album": "release-group", "song": "recording"}[entity["entity_type"]]
    return {
        "match_version": MATCH_VERSION,
        "wiki": entity["wiki"],
        "pageid": entity["pageid"],
        "title": entity["title"],
        "url": entity["url"],
        "entity_type": entity["entity_type"],
        "mb_type": mb_type,
        "query": entity["search_name"],
        "artist_hint": entity.get("artist_hint") or None,
        "release_kind": entity.get("release_kind"),
        "year": entity.get("year"),
    }


def match_entities(
    client: MusicBrainzClient,
    entities: list[dict[str, Any]],
    matches_path: Path,
    groups: dict[str, str] | None = None,
    artist_cache: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    existing = {
        (row.get("wiki"), row.get("pageid")): row
        for row in load_jsonl(matches_path)
        if row.get("match_version") == MATCH_VERSION
    }
    current_ids = {(entity["wiki"], entity["pageid"]) for entity in entities}
    preserved = [row for key, row in existing.items() if key not in current_ids]
    matches = []
    pending = []
    for entity in entities:
        previous = existing.get((entity["wiki"], entity["pageid"]))
        if reusable(previous, entity):
            matches.append(previous)
        else:
            pending.append(entity)
    print(f"[musicbrainz] match {len(pending)}/{len(entities)}", flush=True)
    groups = groups if groups is not None else {}
    artist_cache = artist_cache if artist_cache is not None else {}
    by_id = {(entity["wiki"], entity["pageid"]): entity for entity in entities}
    for row in matches:
        if row.get("entity_type") != "artist" or row.get("status") != "matched" or not row.get("mbid"):
            continue
        groups[normalize_name(row.get("title"))] = row["mbid"]
        source = by_id.get((row.get("wiki"), row.get("pageid")))
        for name in (source or {}).get("person_names") or []:
            groups.setdefault(normalize_name(name), row["mbid"])
    for index, entity in enumerate(pending, start=1):
        record = blank_match(entity)
        try:
            linked = linked_id(entity)
            if linked:
                record.update(match_link(client, entity, linked))
            elif entity["entity_type"] == "artist":
                record.update(match_artist(client, entity, groups, artist_cache))
            elif entity["search_name"]:
                record.update(match_work(client, entity))
            else:
                record.update({"status": "unmatched", "source": "search", "mbid": None, "mb_name": None, "score": None, "candidates": []})
        except Exception as exc:
            record.update({"status": "error", "source": "search", "mbid": None, "mb_name": None, "score": None, "candidates": [], "error": str(exc)})
            print(f"[musicbrainz] fail {entity['wiki']} {entity['title']}", flush=True)
        if record.get("status") == "matched" and record.get("entity_type") == "artist" and record.get("mbid"):
            groups[normalize_name(entity["title"])] = record["mbid"]
            for name in entity.get("person_names") or []:
                groups.setdefault(normalize_name(name), record["mbid"])
        matches.append(record)
        atomic_jsonl(matches_path, preserved + matches)
        if index % 25 == 0 or index == len(pending):
            print(f"[musicbrainz] {index}/{len(pending)}", flush=True)
    return matches


def artist_index(matches: list[dict[str, Any]], artists: dict[str, dict[str, Any]]) -> dict[str, str]:
    index: dict[str, str] = {}
    for row in matches:
        if row.get("entity_type") == "artist" and row.get("status") == "matched" and row.get("mbid"):
            index.setdefault(normalize_name(row.get("title")), row["mbid"])
            index.setdefault(normalize_name(row.get("mb_name")), row["mbid"])
            index.setdefault(normalize_name(row.get("query")), row["mbid"])
    for artist in artists.values():
        if not artist.get("id"):
            continue
        index.setdefault(normalize_name(artist.get("name")), artist["id"])
        for alias in artist.get("aliases") or []:
            index.setdefault(normalize_name(alias.get("name")), artist["id"])
    return index


def attach_artist_ids(entities: list[dict[str, Any]], index: dict[str, str]) -> None:
    for entity in entities:
        if entity["entity_type"] == "artist" or entity.get("various"):
            continue
        mbid = None
        query_name = None
        for name in entity.get("artists") or []:
            found = index.get(normalize_name(name))
            if found:
                mbid = found
                query_name = name
                break
        if query_name is None and entity.get("artists"):
            query_name = entity["artists"][0]
        entity["artist_mbid"] = mbid
        entity["artist_query"] = query_name


def compact_artist(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": data.get("id"),
        "name": data.get("name"),
        "sort-name": data.get("sort-name"),
        "type": data.get("type"),
        "disambiguation": data.get("disambiguation"),
        "country": data.get("country"),
        "area": (data.get("area") or {}).get("name"),
        "life-span": data.get("life-span"),
        "aliases": [
            {"name": alias.get("name"), "sort-name": alias.get("sort-name"), "type": alias.get("type"), "locale": alias.get("locale")}
            for alias in (data.get("aliases") or [])
        ],
        "tags": [{"name": tag.get("name"), "count": tag.get("count")} for tag in (data.get("tags") or [])],
        "relations": data.get("relations") or [],
        "url": f"https://musicbrainz.org/artist/{data.get('id')}" if data.get("id") else None,
    }


def compact_release_group(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": data.get("id"),
        "title": data.get("title"),
        "primary-type": data.get("primary-type"),
        "secondary-types": data.get("secondary-types") or [],
        "first-release-date": data.get("first-release-date"),
        "disambiguation": data.get("disambiguation"),
        "artist-credit": data.get("artist-credit") or [],
        "releases": [
            {"id": item.get("id"), "title": item.get("title"), "status": item.get("status"), "date": item.get("date"), "country": item.get("country")}
            for item in (data.get("releases") or [])
        ],
        "tags": [{"name": tag.get("name"), "count": tag.get("count")} for tag in (data.get("tags") or [])],
        "relations": data.get("relations") or [],
        "url": f"https://musicbrainz.org/release-group/{data.get('id')}" if data.get("id") else None,
    }


def compact_release(data: dict[str, Any]) -> dict[str, Any]:
    media = []
    for medium in data.get("media") or []:
        tracks = []
        for track in medium.get("tracks") or []:
            recording = track.get("recording") or {}
            tracks.append(
                {
                    "id": track.get("id"),
                    "position": track.get("position"),
                    "number": track.get("number"),
                    "title": track.get("title") or recording.get("title"),
                    "length": track.get("length"),
                    "recording": {
                        "id": recording.get("id"),
                        "title": recording.get("title"),
                        "length": recording.get("length"),
                        "disambiguation": recording.get("disambiguation"),
                    },
                }
            )
        media.append(
            {
                "position": medium.get("position"),
                "title": medium.get("title"),
                "format": medium.get("format"),
                "track-count": medium.get("track-count"),
                "tracks": tracks,
            }
        )
    release_group = data.get("release-group") or {}
    return {
        "id": data.get("id"),
        "title": data.get("title"),
        "status": data.get("status"),
        "date": data.get("date"),
        "country": data.get("country"),
        "barcode": data.get("barcode"),
        "disambiguation": data.get("disambiguation"),
        "artist-credit": data.get("artist-credit") or [],
        "release-group": {
            "id": release_group.get("id"),
            "title": release_group.get("title"),
            "primary-type": release_group.get("primary-type"),
            "secondary-types": release_group.get("secondary-types") or [],
        },
        "media": media,
        "relations": data.get("relations") or [],
        "url": f"https://musicbrainz.org/release/{data.get('id')}" if data.get("id") else None,
    }


def ordered_releases(releases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    official = [item for item in releases if (item.get("status") or "").casefold() == "official"]
    pool = official or list(releases)
    return sorted(pool, key=lambda item: ((item.get("date") or "9999"), item.get("title") or "", item.get("id") or ""))


def track_count(release: dict[str, Any] | None) -> int:
    if not release:
        return 0
    return sum(len(medium.get("tracks") or []) for medium in release.get("media") or [])


def release_complete(group: dict[str, Any] | None, releases: dict[str, dict[str, Any]]) -> bool:
    if not group or not group.get("fetched"):
        return False
    selected = releases.get(group.get("selected_release_id") or "")
    return bool(selected and selected.get("fetched") and track_count(selected))


def fetch_artists(
    client: MusicBrainzClient,
    matches: list[dict[str, Any]],
    artists_path: Path,
) -> dict[str, dict[str, Any]]:
    artists = {row["id"]: row for row in load_jsonl(artists_path) if row.get("id")}
    wanted = sorted(
        {
            row["mbid"]
            for row in matches
            if row.get("status") == "matched" and row.get("entity_type") == "artist" and row.get("mbid")
        }
    )
    pending = [mbid for mbid in wanted if not artists.get(mbid, {}).get("fetched")]
    print(f"[musicbrainz] artists {len(wanted)} pending {len(pending)}", flush=True)
    kept = {}
    for mbid in wanted:
        if artists.get(mbid, {}).get("fetched"):
            kept[mbid] = artists[mbid]
    for index, mbid in enumerate(pending, start=1):
        try:
            row = compact_artist(client.lookup("artist", mbid, inc="aliases+tags+url-rels+artist-rels"))
            row["fetched"] = True
            kept[mbid] = row
        except Exception:
            print(f"[musicbrainz] fail artist {mbid}", flush=True)
        if index % 10 == 0 or index == len(pending):
            atomic_jsonl(artists_path, list(kept.values()))
            print(f"[musicbrainz] artists {index}/{len(pending)}", flush=True)
    atomic_jsonl(artists_path, list(kept.values()))
    return kept


def fetch_album_tracklists(
    client: MusicBrainzClient,
    matches: list[dict[str, Any]],
    release_groups_path: Path,
    releases_path: Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    cached_groups = {row["id"]: row for row in load_jsonl(release_groups_path) if row.get("id")}
    cached_releases = {row["id"]: row for row in load_jsonl(releases_path) if row.get("id")}
    album_ids = sorted(
        {
            row["mbid"]
            for row in matches
            if row.get("status") == "matched" and row.get("entity_type") == "album" and row.get("mbid")
        }
    )
    groups = {}
    releases = {}
    pending = []
    for mbid in album_ids:
        group = cached_groups.get(mbid)
        if release_complete(group, cached_releases):
            groups[mbid] = group
            releases[group["selected_release_id"]] = cached_releases[group["selected_release_id"]]
        else:
            pending.append(mbid)
    print(f"[musicbrainz] release-groups {len(album_ids)} pending {len(pending)}", flush=True)
    for index, mbid in enumerate(pending, start=1):
        try:
            group = compact_release_group(client.lookup("release-group", mbid, inc="artists+releases+tags+url-rels"))
            group["fetched"] = True
            chosen_id = None
            for candidate in ordered_releases(group.get("releases") or [])[:3]:
                if not candidate.get("id"):
                    continue
                cached = cached_releases.get(candidate["id"])
                if cached and cached.get("fetched") and track_count(cached):
                    release = cached
                else:
                    release = compact_release(
                        client.lookup("release", candidate["id"], inc="artists+recordings+media+release-groups+url-rels")
                    )
                    release["fetched"] = True
                releases[release["id"]] = release
                if track_count(release):
                    chosen_id = release["id"]
                    break
            if chosen_id:
                group["selected_release_id"] = chosen_id
            groups[mbid] = group
        except Exception:
            print(f"[musicbrainz] fail release-group {mbid}", flush=True)
        if index % 10 == 0 or index == len(pending):
            atomic_jsonl(release_groups_path, list(groups.values()))
            atomic_jsonl(releases_path, list(releases.values()))
            print(f"[musicbrainz] albums {index}/{len(pending)}", flush=True)
    atomic_jsonl(release_groups_path, list(groups.values()))
    atomic_jsonl(releases_path, list(releases.values()))
    for row in matches:
        if row.get("entity_type") == "album" and row.get("mbid") in groups:
            row["release_mbid"] = groups[row["mbid"]].get("selected_release_id")
    return groups, releases


def album_track_aliases(wikitext: str) -> dict[str, set[str]]:
    aliases: dict[str, set[str]] = {}
    pattern = re.compile(r"\[\[([^\]|#]+)(?:\|[^\]]+)?\]\][\"']?\s*\(([^)]{1,80})\)")
    for match in pattern.finditer(wikitext or ""):
        song = search_name(match.group(1))
        extra = search_name(match.group(2).split(";")[0])
        if not song or not extra or VERSION_NOTE_RE.search(extra):
            continue
        aliases.setdefault(normalize_name(song), set()).add(extra)
    return aliases


def album_alias_index() -> dict[tuple[str, str], dict[str, set[str]]]:
    index: dict[tuple[str, str], dict[str, set[str]]] = {}
    for wiki in WIKIS:
        for page in load_jsonl(RAW_DIR / wiki / "pages.jsonl"):
            if classify_page(page) != "album":
                continue
            aliases = album_track_aliases(page.get("wikitext") or "")
            for name in {page.get("title") or "", search_name(page.get("title") or "")}:
                if name:
                    index[(wiki, normalize_name(name))] = aliases
    return index


def recording_tracks(release: dict[str, Any] | None) -> list[dict[str, str]]:
    tracks = []
    for medium in (release or {}).get("media") or []:
        for track in medium.get("tracks") or []:
            recording = track.get("recording") or {}
            title = track.get("title") or recording.get("title") or ""
            if title and recording.get("id"):
                tracks.append({"title": title, "disambiguation": recording.get("disambiguation") or "", "id": recording["id"]})
    return tracks


def resolve_songs_from_tracklists(
    matches: list[dict[str, Any]],
    entities: list[dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    releases: dict[str, dict[str, Any]],
) -> int:
    by_page = {(entity["wiki"], entity["pageid"]): entity for entity in entities}
    albums: dict[tuple[str, str], dict[str, Any]] = {}
    for row in matches:
        if row.get("entity_type") != "album" or row.get("status") != "matched":
            continue
        group = groups.get(row.get("mbid") or "")
        release = releases.get((group or {}).get("selected_release_id") or "")
        for name in {row.get("title") or "", row.get("query") or "", search_name(row.get("title") or "")}:
            if name:
                albums[(row["wiki"], normalize_name(name))] = release or {}
    aliases = album_alias_index()
    resolved = 0
    for row in matches:
        if row.get("entity_type") != "song" or row.get("status") not in {"ambiguous", "unmatched"}:
            continue
        entity = by_page.get((row.get("wiki"), row.get("pageid")))
        if not entity:
            continue
        labels = [label for label in {row.get("query") or "", row.get("title") or "", entity.get("search_name") or ""} if label]
        song_japanese = any(title_core(label)[1] for label in labels)
        song_solo = bool(re.search(r"\(solo\)|solo version|only audio", " ".join(labels), re.I))
        song_remix = any("remix" in loose_title(label) for label in labels)
        solo_marker = re.compile(r"\(solo\)|solo version|only audio", re.I)
        found = []
        seen = set()
        for part in re.split(r"\s*,\s*", entity.get("album_title") or ""):
            album_name = search_name(part)
            if not album_name:
                continue
            extra = aliases.get((row["wiki"], normalize_name(album_name)), {}).get(normalize_name(row.get("title") or ""), set())
            extra |= aliases.get((row["wiki"], normalize_name(album_name)), {}).get(normalize_name(row.get("query") or ""), set())
            compare = [*labels, *sorted(extra)]
            for track in recording_tracks(albums.get((row["wiki"], normalize_name(album_name)))):
                blob = f"{track['title']} {track['disambiguation']}"
                track_japanese = title_core(blob)[1] or "japanese version" in blob.casefold()
                track_solo = bool(solo_marker.search(blob))
                track_remix = "remix" in loose_title(blob)
                if track_japanese != song_japanese or track_solo != song_solo or track_remix != song_remix:
                    continue
                if track["id"] in seen or not any(titles_match(label, comparable_name(track, "recording")) for label in compare):
                    continue
                seen.add(track["id"])
                found.append(track)
        if len(found) != 1:
            continue
        track = found[0]
        row.update({"status": "matched", "source": "tracklist", "mb_type": "recording", "mbid": track["id"], "mb_name": track["title"], "score": 100})
        resolved += 1
    return resolved


def run(delay_s: float = 1.1) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    matches_path = OUT_DIR / "matches.jsonl"
    artists_path = OUT_DIR / "artists.jsonl"
    release_groups_path = OUT_DIR / "release_groups.jsonl"
    releases_path = OUT_DIR / "releases.jsonl"
    client = MusicBrainzClient(delay_s=delay_s)
    entities = load_wiki_entities()
    primary = {normalize_name(name) for name in ("Shania Twain", "BLACKPINK", "Aya Nakamura")}
    artists_entities = sorted(
        [entity for entity in entities if entity["entity_type"] == "artist"],
        key=lambda entity: (0 if normalize_name(entity["title"]) in primary else 1, entity["wiki"], entity["title"]),
    )
    groups: dict[str, str] = {}
    artist_matches = match_entities(client, artists_entities, matches_path, groups)
    artists = fetch_artists(client, artist_matches, artists_path)
    works = [entity for entity in entities if entity["entity_type"] != "artist"]
    attach_artist_ids(works, artist_index(artist_matches, artists))
    work_matches = match_entities(client, works, matches_path)
    matches = artist_matches + work_matches
    atomic_jsonl(matches_path, matches)
    release_groups, releases = fetch_album_tracklists(client, matches, release_groups_path, releases_path)
    resolved = resolve_songs_from_tracklists(matches, entities, release_groups, releases)
    print(f"[musicbrainz] tracklist matches {resolved}", flush=True)
    atomic_jsonl(matches_path, matches)
    status_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}
    for row in matches:
        status_counts[row.get("status") or "unknown"] = status_counts.get(row.get("status") or "unknown", 0) + 1
        type_counts[row.get("entity_type") or "unknown"] = type_counts.get(row.get("entity_type") or "unknown", 0) + 1
    atomic_json(
        OUT_DIR / "meta.json",
        {
            "extracted_at": now_iso(),
            "user_agent": USER_AGENT,
            "api": API,
            "delay_s": delay_s,
            "api_requests": client.requests,
            "wiki_entities": len(entities),
            "matches": len(matches),
            "status_counts": status_counts,
            "entity_type_counts": type_counts,
            "artists": len(artists),
            "release_groups": len(release_groups),
            "releases": len(releases),
        },
    )
    print(
        f"[musicbrainz] done matches={len(matches)} artists={len(artists)} "
        f"release_groups={len(release_groups)} releases={len(releases)} requests={client.requests}",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract MusicBrainz matches and album tracklists")
    parser.add_argument("--delay", type=float, default=1.1, help="Seconds between API requests (default: 1.1)")
    args = parser.parse_args()
    run(delay_s=args.delay)


if __name__ == "__main__":
    main()
