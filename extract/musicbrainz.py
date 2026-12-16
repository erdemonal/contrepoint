from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Any
import requests

from .store import atomic_json, atomic_jsonl, load_jsonl
from .wikis import USER_AGENT, WIKIS

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
OUT_DIR = RAW_DIR / "musicbrainz"
API = "https://musicbrainz.org/ws/2"

PRIMARY_ARTIST = {
    "shaniapedia": "Shania Twain",
    "blackpink": "BLACKPINK",
    "aya_nakamura": "Aya Nakamura",
}

MB_LINK_RE = re.compile(
    r"https?://(?:www\.)?musicbrainz\.org/(artist|release-group|release|recording)/"
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
    re.I,
)
TAG_RE = re.compile(r"<[^>]+>")
DISAMBIG_RE = re.compile(
    r"\s*\((?:album|song|single|ep|singer|artist|band|group|musician|rapper|"
    r"dvd|video|edition|release|mixtape|soundtrack)[^)]*\)\s*$",
    re.I,
)

ARTIST_TEMPLATES = (
    "template:artist",
    "template:ayanakamurainfobox",
    "template:infobox artist",
    "template:infobox person",
    "template:infobox member",
    "template:infobox members",
    "template:infoboxmember",
)
ALBUM_TEMPLATES = (
    "template:studio album",
    "template:live album",
    "template:video album",
    "template:infobox album",
    "template:infobox_album",
)
SONG_TEMPLATES = (
    "template:song",
    "template:single",
    "template:song/single",
    "template:infobox song",
    "template:infobox single",
    "template:infobox_single/song",
    "template:infobox single/song",
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_text(value: Any) -> str:
    text = TAG_RE.sub("", unescape(str(value or "")))
    return re.sub(r"\s+", " ", text).strip()


def normalize_name(value: Any) -> str:
    text = clean_text(value)
    text = DISAMBIG_RE.sub("", text)
    return re.sub(r"\s+", " ", text).casefold().strip()


def search_name(title: str) -> str:
    return DISAMBIG_RE.sub("", clean_text(title)).strip()


class MusicBrainzClient:
    def __init__(self, delay_s: float = 5.0):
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
            if response.status_code in {429, 503}:
                last_error = RuntimeError(f"HTTP {response.status_code}")
                time.sleep(5)
                continue
            if response.status_code >= 400:
                raise RuntimeError(f"HTTP {response.status_code}: {response.text[:200]}")
            return response.json()
        raise RuntimeError(f"MusicBrainz request failed: {last_error}")

    def search(self, entity: str, query: str, limit: int = 5) -> list[dict[str, Any]]:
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

    def browse(self, entity: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        offset = 0
        list_key = {
            "release-group": "release-groups",
            "release": "releases",
            "recording": "recordings",
        }[entity]
        count_key = {
            "release-group": "release-group-count",
            "release": "release-count",
            "recording": "recording-count",
        }[entity]
        while True:
            page = dict(params)
            page.update({"limit": 100, "offset": offset})
            data = self.get(entity, page)
            batch = data.get(list_key) or []
            rows.extend(batch)
            count = data.get(count_key)
            if not batch:
                break
            offset += len(batch)
            if count is not None and offset >= int(count):
                break
            if len(batch) < 100:
                break
        return rows


def page_templates(page: dict[str, Any]) -> list[str]:
    return [str(t).casefold() for t in (page.get("templates") or [])]


def page_categories(page: dict[str, Any]) -> list[str]:
    return [str(c).replace("_", " ").casefold() for c in (page.get("categories") or [])]


def classify_page(page: dict[str, Any]) -> str | None:
    templates = page_templates(page)
    categories = page_categories(page)
    if any(any(marker == t or marker in t for t in templates) for marker in ARTIST_TEMPLATES):
        return "artist"
    if any(any(marker == t or marker in t for t in templates) for marker in ALBUM_TEMPLATES):
        return "album"
    if any(any(marker == t or marker in t for t in templates) for marker in SONG_TEMPLATES):
        return "song"
    if any(cat in {"people", "singers", "songwriters", "composers", "producers", "members"} for cat in categories):
        return "artist"
    if any("album" in cat for cat in categories):
        return "album"
    if any(cat in {"songs", "singles"} or "song" in cat or "single" in cat for cat in categories):
        return "song"
    return None


def entity_label(item: dict[str, Any], entity: str) -> str:
    if entity == "artist":
        return item.get("name") or ""
    return item.get("title") or ""


def decide_match(entity: str, query: str, hits: list[dict[str, Any]]) -> dict[str, Any]:
    wanted = normalize_name(query)
    exact = [hit for hit in hits if normalize_name(entity_label(hit, entity)) == wanted]
    candidates = [
        {
            "id": hit.get("id"),
            "name": entity_label(hit, entity),
            "score": hit.get("score"),
            "type": hit.get("type") or hit.get("primary-type"),
            "disambiguation": hit.get("disambiguation"),
        }
        for hit in hits
    ]
    if len(exact) == 1:
        hit = exact[0]
        return {
            "status": "matched",
            "mbid": hit.get("id"),
            "mb_name": entity_label(hit, entity),
            "score": hit.get("score"),
            "candidates": candidates,
        }
    if len(exact) > 1:
        return {"status": "ambiguous", "mbid": None, "mb_name": None, "score": None, "candidates": candidates}
    return {"status": "unmatched", "mbid": None, "mb_name": None, "score": None, "candidates": candidates}


def search_query(entity: str, name: str, artist: str | None) -> str:
    quoted = quote_query(name)
    if entity == "artist":
        return f'artist:"{quoted}"'
    if entity == "release-group" and artist:
        return f'releasegroup:"{quoted}" AND artist:"{quote_query(artist)}"'
    if entity == "recording" and artist:
        return f'recording:"{quoted}" AND artist:"{quote_query(artist)}"'
    if entity == "release-group":
        return f'releasegroup:"{quoted}"'
    return f'recording:"{quoted}"'


def quote_query(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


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


def pick_release(releases: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not releases:
        return None
    official = [item for item in releases if (item.get("status") or "").casefold() == "official"]
    pool = official or releases
    pool = sorted(pool, key=lambda item: ((item.get("date") or "9999"), item.get("title") or "", item.get("id") or ""))
    return pool[0]


def load_wiki_entities() -> list[dict[str, Any]]:
    entities: list[dict[str, Any]] = []
    for wiki in WIKIS:
        for page in load_jsonl(RAW_DIR / wiki / "pages.jsonl"):
            if page.get("redirect"):
                continue
            kind = classify_page(page)
            if not kind:
                continue
            entities.append(
                {
                    "wiki": wiki,
                    "pageid": page.get("pageid"),
                    "title": page.get("title"),
                    "url": page.get("url") or page.get("canonicalurl"),
                    "entity_type": kind,
                    "search_name": search_name(page.get("title") or ""),
                    "primary_artist": PRIMARY_ARTIST[wiki],
                    "extlinks": page.get("extlinks") or [],
                }
            )
    return entities


def mb_entity_for(kind: str) -> str:
    return {"artist": "artist", "album": "release-group", "song": "recording"}[kind]


def match_entities(client: MusicBrainzClient, entities: list[dict[str, Any]], matches_path: Path) -> list[dict[str, Any]]:
    existing = {(row.get("wiki"), row.get("pageid")): row for row in load_jsonl(matches_path)}
    matches: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    for entity in entities:
        previous = existing.get((entity["wiki"], entity["pageid"]))
        if previous is None or previous.get("status") == "error":
            pending.append(entity)
        else:
            matches.append(previous)
    print(f"[musicbrainz] matching {len(pending)}/{len(entities)}", flush=True)
    for index, entity in enumerate(pending, start=1):
        mb_type = mb_entity_for(entity["entity_type"])
        wanted = {
            "artist": {"artist"},
            "album": {"release-group", "release"},
            "song": {"recording"},
        }[entity["entity_type"]]
        linked = None
        for url in entity["extlinks"]:
            match = MB_LINK_RE.search(url or "")
            if match and match.group(1).lower() in wanted:
                linked = (match.group(1).lower(), match.group(2).lower())
                break
        record = {
            "wiki": entity["wiki"],
            "pageid": entity["pageid"],
            "title": entity["title"],
            "url": entity["url"],
            "entity_type": entity["entity_type"],
            "mb_type": mb_type,
            "query": entity["search_name"],
            "artist_hint": entity["primary_artist"] if entity["entity_type"] != "artist" else None,
        }
        try:
            if linked:
                linked_type, mbid = linked
                if linked_type == "release" and entity["entity_type"] == "album":
                    release = client.lookup("release", mbid, inc="release-groups")
                    rg = release.get("release-group") or {}
                    record.update(
                        {
                            "status": "matched",
                            "source": "extlink",
                            "mbid": rg.get("id") or mbid,
                            "mb_name": rg.get("title") or release.get("title"),
                            "score": 100,
                            "release_mbid": mbid,
                            "candidates": [],
                        }
                    )
                else:
                    looked = client.lookup(linked_type if linked_type != "release-group" else "release-group", mbid)
                    record.update(
                        {
                            "status": "matched",
                            "source": "extlink",
                            "mbid": mbid,
                            "mb_name": entity_label(looked, mb_type if linked_type != "release" else "release"),
                            "score": 100,
                            "candidates": [],
                        }
                    )
                    if linked_type != mb_type and linked_type == "release-group":
                        record["mb_type"] = "release-group"
            else:
                hits = client.search(
                    mb_type,
                    search_query(mb_type, entity["search_name"], record["artist_hint"]),
                    limit=5,
                )
                decision = decide_match(mb_type, entity["search_name"], hits)
                record.update(decision)
                record["source"] = "search"
        except Exception as exc:  # noqa: BLE001
            record.update(
                {
                    "status": "error",
                    "source": "search",
                    "mbid": None,
                    "mb_name": None,
                    "score": None,
                    "candidates": [],
                    "error": str(exc),
                }
            )
            print(f"[musicbrainz] FAIL {entity['wiki']} {entity['title']}: {exc}", flush=True)
        matches.append(record)
        atomic_jsonl(matches_path, matches)
        if index % 10 == 0 or index == len(pending):
            print(f"[musicbrainz] matched {index}/{len(pending)}", flush=True)
    return matches


def ensure_artist(client: MusicBrainzClient, mbid: str, artists: dict[str, dict[str, Any]]) -> None:
    if artists.get(mbid, {}).get("fetched"):
        return
    data = client.lookup("artist", mbid, inc="aliases+tags+url-rels+artist-rels")
    row = compact_artist(data)
    row["fetched"] = True
    artists[mbid] = row


def ensure_release_group(
    client: MusicBrainzClient,
    mbid: str,
    release_groups: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    if release_groups.get(mbid, {}).get("fetched"):
        return release_groups[mbid]
    data = client.lookup("release-group", mbid, inc="artists+releases+tags+url-rels")
    row = compact_release_group(data)
    row["fetched"] = True
    release_groups[mbid] = row
    return row


def ensure_release_with_tracks(
    client: MusicBrainzClient,
    mbid: str,
    releases: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    if releases.get(mbid, {}).get("fetched"):
        return releases[mbid]
    data = client.lookup("release", mbid, inc="artists+recordings+media+release-groups+url-rels")
    row = compact_release(data)
    row["fetched"] = True
    releases[mbid] = row
    return row


def fetch_album_tracklists(
    client: MusicBrainzClient,
    matches: list[dict[str, Any]],
    artists_path: Path,
    release_groups_path: Path,
    releases_path: Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    artists = {row["id"]: row for row in load_jsonl(artists_path) if row.get("id")}
    release_groups = {row["id"]: row for row in load_jsonl(release_groups_path) if row.get("id")}
    releases = {row["id"]: row for row in load_jsonl(releases_path) if row.get("id")}

    artist_ids = sorted(
        {
            row["mbid"]
            for row in matches
            if row.get("status") == "matched" and row.get("entity_type") == "artist" and row.get("mbid")
        }
    )
    primary_names = {normalize_name(name) for name in PRIMARY_ARTIST.values()}
    primary_artist_ids = sorted(
        {
            row["mbid"]
            for row in matches
            if row.get("status") == "matched"
            and row.get("entity_type") == "artist"
            and row.get("mbid")
            and normalize_name(row.get("title") or "") in primary_names
        }
    )
    album_ids = sorted(
        {
            row["mbid"]
            for row in matches
            if row.get("status") == "matched" and row.get("entity_type") == "album" and row.get("mbid")
        }
    )

    album_ids.extend(release_groups.keys())
    pending_artists = [mbid for mbid in artist_ids if not artists.get(mbid, {}).get("fetched")]
    print(
        f"[musicbrainz] artists {len(artist_ids)} pending {len(pending_artists)} "
        f"primary {len(primary_artist_ids)} albums {len(set(album_ids))}",
        flush=True,
    )
    for index, mbid in enumerate(pending_artists, start=1):
        try:
            ensure_artist(client, mbid, artists)
        except Exception as exc:  # noqa: BLE001
            print(f"[musicbrainz] FAIL artist {mbid}: {exc}", flush=True)
        if index % 10 == 0 or index == len(pending_artists):
            atomic_jsonl(artists_path, list(artists.values()))
            print(f"[musicbrainz] artist lookup {index}/{len(pending_artists)}", flush=True)

    if any(row.get("fetched") for row in release_groups.values()):
        print("[musicbrainz] skip primary discography (already fetched)", flush=True)
    else:
        for index, mbid in enumerate(primary_artist_ids, start=1):
            try:
                groups = client.browse(
                    "release-group",
                    {"artist": mbid, "type": "album", "inc": "artist-credits"},
                )
                for group in groups:
                    gid = group.get("id")
                    if not gid:
                        continue
                    album_ids.append(gid)
                    if gid not in release_groups:
                        release_groups[gid] = compact_release_group(group)
            except Exception as exc:  # noqa: BLE001
                print(f"[musicbrainz] FAIL discography {mbid}: {exc}", flush=True)
            atomic_jsonl(release_groups_path, list(release_groups.values()))
            print(f"[musicbrainz] primary discography {index}/{len(primary_artist_ids)}", flush=True)

    album_ids = sorted(set(album_ids))
    pending_albums = [
        mbid
        for mbid in album_ids
        if not (
            release_groups.get(mbid, {}).get("fetched")
            and release_groups.get(mbid, {}).get("selected_release_id")
            and releases.get(release_groups[mbid]["selected_release_id"], {}).get("fetched")
        )
    ]
    print(
        f"[musicbrainz] release-groups {len(album_ids)} pending {len(pending_albums)}",
        flush=True,
    )
    for index, mbid in enumerate(pending_albums, start=1):
        try:
            group = ensure_release_group(client, mbid, release_groups)
            chosen = pick_release(group.get("releases") or [])
            if chosen and chosen.get("id"):
                ensure_release_with_tracks(client, chosen["id"], releases)
                group["selected_release_id"] = chosen["id"]
                release_groups[mbid] = group
        except Exception as exc:  # noqa: BLE001
            print(f"[musicbrainz] FAIL release-group {mbid}: {exc}", flush=True)
        if index % 10 == 0 or index == len(pending_albums):
            atomic_jsonl(release_groups_path, list(release_groups.values()))
            atomic_jsonl(releases_path, list(releases.values()))
            print(f"[musicbrainz] albums {index}/{len(pending_albums)}", flush=True)

    atomic_jsonl(artists_path, list(artists.values()))
    atomic_jsonl(release_groups_path, list(release_groups.values()))
    atomic_jsonl(releases_path, list(releases.values()))
    return artists, release_groups, releases


def run(delay_s: float = 5.0) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    matches_path = OUT_DIR / "matches.jsonl"
    artists_path = OUT_DIR / "artists.jsonl"
    release_groups_path = OUT_DIR / "release_groups.jsonl"
    releases_path = OUT_DIR / "releases.jsonl"
    meta_path = OUT_DIR / "meta.json"

    client = MusicBrainzClient(delay_s=delay_s)
    entities = load_wiki_entities()
    matches = match_entities(client, entities, matches_path)
    artists, release_groups, releases = fetch_album_tracklists(
        client, matches, artists_path, release_groups_path, releases_path
    )

    status_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}
    for row in matches:
        status_counts[row.get("status") or "unknown"] = status_counts.get(row.get("status") or "unknown", 0) + 1
        type_counts[row.get("entity_type") or "unknown"] = type_counts.get(row.get("entity_type") or "unknown", 0) + 1

    atomic_json(
        meta_path,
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
            "primary_artists": PRIMARY_ARTIST,
        },
    )
    print(
        f"[musicbrainz] done matches={len(matches)} artists={len(artists)} "
        f"release_groups={len(release_groups)} releases={len(releases)} requests={client.requests}",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract MusicBrainz matches and album tracklists")
    parser.add_argument("--delay", type=float, default=5.0, help="Seconds between API requests (default: 5.0)")
    args = parser.parse_args()
    run(delay_s=args.delay)


if __name__ == "__main__":
    main()
