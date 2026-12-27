from __future__ import annotations

import argparse
import json
import re
import unicodedata
from html import unescape
from pathlib import Path
from urllib.parse import quote, unquote, urlencode, urlparse
from urllib.request import Request, urlopen

import mwparserfromhell

from extract.musicbrainz import (
    EDITION_BREAK_RE,
    clock_seconds,
    listed_tracks,
    listing_body,
    normalize_name,
    search_name,
)
from transform.turtle import Graph, literal

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PRIMARY_ALIASES = ROOT / "data" / "musicbrainz_primary_aliases.json"
CP = "https://w3id.org/contrepoint/"
SCHEMA = "https://schema.org/"
MO = "http://purl.org/ontology/mo/"
PROV = "http://www.w3.org/ns/prov#"
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
RDFS_LABEL = "http://www.w3.org/2000/01/rdf-schema#label"
OWL_SAME = "http://www.w3.org/2002/07/owl#sameAs"
XSD = "http://www.w3.org/2001/XMLSchema#"

WIKIS = ("shaniapedia", "blackpink", "aya_nakamura")
EMPTY = {
    "", "n/a", "n/ a", "na", "tba", "tbd", "unknown", "???", "none", "-", "—",
    "null", "undefined",
}
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
FLAG_LANG = {"ko": "ko", "en": "en", "ja": "ja", "th": "th", "zh": "zh", "zh-cn": "zh"}
LINK_RE = re.compile(r"\[\[([^\[\]]+)\]\]")
WIKILINK_RE = LINK_RE
FILE_PARAM_RE = re.compile(
    r"^(?:\d+\s*px|thumb|thumbnail|frame|frameless|border|left|right|center|none|"
    r"baseline|sub|super|top|text-top|middle|bottom|text-bottom|upright(?:=.*)?|"
    r"link=.*|alt=.*|page=.*|class=.*|lang=.*)$",
    re.I,
)
EXT_LINK_RE = re.compile(r"\[(https?://[^\]\s]+)(?:\s+([^\]]+))?\]")
HREF_URL_RE = re.compile(r"""href\s*=\s*["'](https?://[^"']+)["']""", re.I)
LINK_URL_RE = re.compile(r"""(?:^|[|\s])link=(https?://[^\]|\s"']+)""", re.I)
BARE_URL_RE = re.compile(r"""https?://[^\s\]\|<>"'{}]+""")
IMAGE_URL_RE = re.compile(r"/images/.+\.(?:png|jpe?g|gif|webp|svg)(?:$|[/?])", re.I)
SAME_URLS = {"wikidata", "viaf", "official homepage", "wikipedia", "imdb", "discogs", "allmusic"}
STATUS = {
    "official": MO + "official",
    "bootleg": MO + "bootleg",
    "promotion": MO + "promotion",
}
FORMATS = {
    "cd": SCHEMA + "CDFormat",
    "digital media": SCHEMA + "DigitalFormat",
    "dvd": SCHEMA + "DVDFormat",
    "dvd-video": SCHEMA + "DVDFormat",
    '12" vinyl': SCHEMA + "VinylFormat",
    "vinyl": SCHEMA + "VinylFormat",
}
PRODUCTION = {
    "studio album": SCHEMA + "StudioAlbum",
    "live": SCHEMA + "LiveAlbum",
    "live album": SCHEMA + "LiveAlbum",
    "compilation": SCHEMA + "CompilationAlbum",
    "soundtrack": SCHEMA + "SoundtrackAlbum",
}
RELEASE_KIND = {
    "album": SCHEMA + "AlbumRelease",
    "single": SCHEMA + "SingleRelease",
    "digital single": SCHEMA + "SingleRelease",
    "ep": SCHEMA + "EPRelease",
    "extended play": SCHEMA + "EPRelease",
}
LYRIC_LANG = {
    "han": "ko", "kor": "ko", "eng": "en", "jpn": "ja", "spa": "es", "ind": "id",
}
TEMPLATE_KIND = {
    "song": "song", "infobox song": "song", "infobox single": "song",
    "infobox single/song": "song", "single": "song", "song/single": "song",
    "ayanakamurainfobox": "person",
    "studio album": "album", "live album": "album", "video album": "album",
    "demo album": "album", "infobox album": "album",
    "band": "group", "infobox artist": "group",
    "artist": "person", "infobox person": "person", "infobox members": "person",
    "infoboxmember": "person",
    "movie": "movie", "infobox documentary": "movie",
    "tv series": "series", "infobox show": "series", "infoboxshow": "series",
    "world tour": "tour", "infobox tour": "tour", "infoboxtour": "tour",
    "infobox concert/tour/performance": "tour",
    "infobox event": "event", "infobox solostage": "event", "infoboxsolostage": "event",
    "infobox solo stage": "event",
    "infobox animal": "animal", "infoboxanimal": "animal",
    "infobox pairing": "pairing", "infoboxpairing": "pairing", "infobox ship": "pairing",
    "company": "org", "infobox company": "org", "infobox company/organization": "org",
    "infobox magazine": "magazine",
    "app": "app", "infobox app": "app",
    "infobox item": "product",
    "infobox character": "character",
    "youtube channel": "channel", "infobox youtubeshow": "channel",
    "infoboxyoutubeshow": "channel", "infobox you tube show": "channel",
    "ayanakamura infobox": "person", "aya nakamura infobox": "person",
}
KIND_ORDER = (
    "character", "animal", "pairing", "person", "group", "song", "album",
    "movie", "series", "tour", "event", "org", "magazine", "app", "product", "channel",
)
KIND_TYPE = {
    "person": SCHEMA + "Person",
    "group": SCHEMA + "MusicGroup",
    "song": SCHEMA + "MusicComposition",
    "album": SCHEMA + "MusicAlbum",
    "movie": SCHEMA + "Movie",
    "series": SCHEMA + "TVSeries",
    "tour": SCHEMA + "EventSeries",
    "event": SCHEMA + "Event",
    "animal": CP + "Animal",
    "pairing": CP + "FanPairing",
    "org": SCHEMA + "Organization",
    "magazine": SCHEMA + "Periodical",
    "app": SCHEMA + "SoftwareApplication",
    "product": SCHEMA + "Product",
    "character": CP + "FictionalCharacter",
    "channel": SCHEMA + "WebSite",
    "page": SCHEMA + "Thing",
}
FIELD_LANG = {
    "name full en": "en",
    "name full ko": "ko",
    "name hangul": "ko",
    "title hangul": "ko",
    "hangul": "ko",
    "name thai": "th",
    "korean": "ko",
    "japanese": "ja",
    "thai": "th",
    "name english": "en",
    "name katakana": "ja",
    "name hanja": "ko-Hani",
    "hanja": "ko-Hani",
    "hiragana": "ja",
    "katakana": "ja",
    "kanji": "ja",
}
# Infobox fields that give the entity's usual name in another language.
DISPLAY_NAME_FIELDS = {"stage name", "korean", "japanese", "thai", "name english", "name katakana"}
# Script fields that name an organization or work; on a person they often hold a legal name.
SCRIPT_NAME_FIELDS = {"hangul", "hanja", "hiragana", "katakana", "kanji"}
# Templates whose "name" parameter is a full personal name rather than the infobox heading.
FULL_NAME_TEMPLATES = {("shaniapedia", "artist")}
INTRO_LANG = {
    "korean": "ko", "hangul": "ko", "japanese": "ja", "thai": "th", "chinese": "zh",
    "french": "fr", "spanish": "es", "english": "en",
}
NATIVE_SCRIPT_RE = r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\u0e00-\u0e7f"
NATIVE_NAME_RE = re.compile(
    rf"^([{NATIVE_SCRIPT_RE}][{NATIVE_SCRIPT_RE}0-9・ー]*(?:\s+[{NATIVE_SCRIPT_RE}][{NATIVE_SCRIPT_RE}0-9・ー]*)*)"
)
LANGUAGE_SCRIPTS = {
    "ko": {"HANGUL", "CJK"}, "ja": {"HIRAGANA", "KATAKANA", "CJK"}, "zh": {"CJK"},
    "th": {"THAI"}, "lo": {"LAO"}, "my": {"MYANMAR"}, "shn": {"MYANMAR"}, "km": {"KHMER"},
    "bo": {"TIBETAN"}, "ru": {"CYRILLIC"}, "uk": {"CYRILLIC"}, "bg": {"CYRILLIC"},
    "be": {"CYRILLIC"}, "mk": {"CYRILLIC"}, "sr": {"CYRILLIC", "LATIN"}, "mn": {"CYRILLIC", "MONGOLIAN"},
    "tg": {"CYRILLIC"}, "ky": {"CYRILLIC"}, "kk": {"CYRILLIC", "LATIN", "ARABIC"},
    "ar": {"ARABIC"}, "fa": {"ARABIC"}, "ckb": {"ARABIC"}, "ks": {"ARABIC", "DEVANAGARI"},
    "he": {"HEBREW"}, "hy": {"ARMENIAN"}, "ka": {"GEORGIAN"}, "el": {"GREEK"}, "dv": {"THAANA"},
    "hi": {"DEVANAGARI"}, "ne": {"DEVANAGARI"}, "mr": {"DEVANAGARI"}, "bn": {"BENGALI"},
    "as": {"BENGALI"}, "te": {"TELUGU"}, "ml": {"MALAYALAM"}, "si": {"SINHALA"},
}
SCRIPT_SUBTAGS = {"latn": {"LATIN"}, "arab": {"ARABIC"}, "hans": {"CJK"}, "hant": {"CJK"}, "hani": {"CJK"}, "cyrl": {"CYRILLIC"}}
TITLE_DISAMBIG = {"album", "song", "single", "ep", "fandom", "channel", "residency", "band", "group"}


def local(*parts: object) -> str:
    return CP + "id/" + "/".join(quote(str(part), safe="") for part in parts)


def wikilink_parts(inner: str) -> tuple[str, str]:
    parts = [part.strip() for part in (inner or "").split("|")]
    target = parts[0]
    params = parts[1:]
    prefix = target.split(":", 1)[0].casefold()
    if prefix in {"file", "image", "media"}:
        link = ""
        caption = ""
        for param in params:
            if param.casefold().startswith("link="):
                link = param.split("=", 1)[1].strip()
            elif param and not FILE_PARAM_RE.match(param):
                caption = param
        chosen = link or caption
        return chosen, chosen
    label = params[-1] if params else target
    return target.split("#", 1)[0].strip(), (label or target).strip()


def wikilink_text(inner: str) -> str:
    _target, label = wikilink_parts(inner)
    return label


WP_TEMPLATE_RE = re.compile(r"\{\{\s*WP\s*\|([^{}]*)\}\}", re.I)


def expand_wiki_templates(value: str) -> str:
    def replacement(match: re.Match[str]) -> str:
        parts = [part.strip() for part in match.group(1).split("|")]
        title = ""
        label = ""
        if len(parts) >= 3:
            title, label = parts[1], parts[2]
        elif len(parts) == 2:
            title = parts[1]
        elif parts:
            title = parts[0]
        chosen = label or title
        return f"[[{chosen}]]" if chosen else " "

    return WP_TEMPLATE_RE.sub(replacement, value or "")


def wikilinks(value: str) -> list[tuple[str, str]]:
    return [wikilink_parts(match.group(1)) for match in WIKILINK_RE.finditer(expand_wiki_templates(value or ""))]


def entity_wikilinks(value: str) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for match in WIKILINK_RE.finditer(expand_wiki_templates(value or "")):
        inner = match.group(1)
        raw_target = inner.split("|", 1)[0].strip()
        prefix = raw_target.split(":", 1)[0].casefold()
        if prefix in {"file", "image", "media"}:
            continue
        target, label = wikilink_parts(inner)
        fragment = raw_target.split("#", 1)[1].strip() if "#" in raw_target else ""
        found.append((target, label, fragment))
    return found


def fold_name(value: str) -> str:
    text = (value or "").replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    return re.sub(r"\s+", " ", text).strip().casefold()


VERIFIED_PERSON_NAMES = {
    ("blackpink", "any allen"): "Amy Allen",
}


def canonical_person_name(wiki: str, name: str, page: tuple[str, int] | None = None) -> str:
    folded = fold_name(name)
    mapped = VERIFIED_PERSON_NAMES.get((wiki, folded))
    if mapped:
        return mapped
    if page == ("blackpink", 27995) and folded == "spry":
        return "Tyler Spry"
    return name


COUNTERPART_DISAMBIG = {"album", "song", "minialbum", "mini-album", "mini album", "single", "ep"}


def counterpart_name(original: str, counterpart: str) -> str | None:
    original_fold = (original or "").casefold()
    cleaned = (counterpart or "").strip()

    def keep(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        if f"({inner})".casefold() in original_fold:
            return match.group(0)
        if inner.casefold() in COUNTERPART_DISAMBIG:
            return ""
        return match.group(0)

    cleaned = re.sub(r"\s*\(([^)]+)\)", keep, cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or None


VERSION_MARK_RE = re.compile(r"\b(instrumental|inst\.?|remix|live|acoustic|demo|a cappella|sped up|slowed down|extended)\b", re.I)


def version_mismatch(label: str, target: str) -> bool:
    label_marks = {item.casefold() for item in VERSION_MARK_RE.findall(label or "")}
    target_marks = {item.casefold() for item in VERSION_MARK_RE.findall(target or "")}
    return bool(label_marks - target_marks)


def titles_equivalent(left: str, right: str) -> bool:
    a = fold_name(left)
    b = fold_name(right)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) < len(b) else (b, a)
    return longer in {shorter + "!", shorter + "?"} and longer[:-1] == shorter


def strip_presentation_quotes(value: str) -> str:
    text = re.sub(r"\s+", " ", value or "").strip()
    quoted = re.fullmatch(r'["“](.+?)["”]\s*(.*)', text)
    if quoted:
        title = quoted.group(1).strip()
        rest = quoted.group(2).strip()
        return f"{title} {rest}".strip() if rest else title
    if text[:1] in {'"', "“"} and '"' not in text[1:] and "”" not in text[1:]:
        return text[1:].strip()
    paired = re.fullmatch(r'"(.+)"', text)
    if paired and '"' not in paired.group(1):
        return paired.group(1).strip()
    return text


def performed_parts(value: str) -> tuple[str, str]:
    text = strip_presentation_quotes(value)
    match = re.fullmatch(r"(.+?)\s*\(by\s+([^)]+)\)", text, flags=re.I)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    return text, ""


def decode_wiki_target(target: str) -> str:
    text = unquote(unescape(target or "")).replace("_", " ")
    return re.sub(r"\s+", " ", text).strip()


def local_title(target: str) -> str:
    text = decode_wiki_target(target)
    lowered = text.casefold()
    for prefix in ("wikipedia:", "wp:", "w:"):
        if lowered.startswith(prefix):
            text = text[len(prefix) :]
            lowered = text.casefold()
            break
    if lowered.startswith("c:"):
        parts = text.split(":", 2)
        if len(parts) == 3 and parts[2]:
            text = parts[2]
    return text.replace("_", " ").strip()


def extracted_urls(value: str) -> list[str]:
    text = unescape(value or "")
    found = HREF_URL_RE.findall(text) + LINK_URL_RE.findall(text)
    if not found:
        found = BARE_URL_RE.findall(text)
    cleaned: list[str] = []
    for url in found:
        url = url.rstrip(".,);")
        if url.startswith(("http://", "https://")) and not IMAGE_URL_RE.search(url):
            cleaned.append(url)
    return list(dict.fromkeys(cleaned))


def plain(value: str) -> str:
    text = unescape(expand_wiki_templates(value or ""))
    text = re.sub(
        r"\{\{\s*Birth date(?: and age)?\s*\|(\d{4})\|(\d{1,2})\|(\d{1,2})[^}]*\}\}",
        lambda match: f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}",
        text,
        flags=re.I,
    )
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = WIKILINK_RE.sub(lambda match: wikilink_text(match.group(1)), text)
    text = re.sub(r"\{\{[^{}]*\}\}", " ", text)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = text.replace("<br<", "\n").replace("<BR<", "\n")
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("'''", "").replace("''", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return text.strip()


def display_text(value: str) -> str:
    text = EXT_LINK_RE.sub(lambda match: (match.group(2) or match.group(1)).strip(), plain(value))
    return re.sub(r"[ \t]+", " ", text).strip()


FILE_PREFIXES = ("file:", "image:", "media:", "category:")
SKIP_TAGS = {"gallery", "tabber", "imagemap", "ref", "references", "poem", "blockquote"}
SKIP_TEMPLATES = {"citation needed", "cn", "fact"}
PLACEHOLDER_DESCRIPTIONS = {"tba", "tbd", "n/a", "na", "none", "unknown"}
CHROME_MARKERS = (
    "left-align",
    "play-small",
    "stream now",
    "read more",
    "pencil edits",
    "did you know",
    "pages article",
)


def lead_wikitext(wikitext: str) -> str:
    lines: list[str] = []
    depth = 0
    for line in (wikitext or "").splitlines():
        if depth <= 0 and (
            re.match(r"^\s*={2,}", line) or re.match(r"^\s*<(?:tabber|gallery)\b", line, re.I)
        ):
            break
        lines.append(line)
        depth += line.count("{{") - line.count("}}")
        if depth < 0:
            depth = 0
    return "\n".join(lines)


def introductory_text(wikitext: str, title: str) -> str:
    text = lead_wikitext(wikitext)
    text = re.sub(r"(?i)<br\s*/?>", " ", text)
    text = re.sub(r"\{\{\s*PAGENAME\s*\}\}", title or "", text, flags=re.I)
    parsed = mwparserfromhell.parse(text)
    for link in list(parsed.filter_wikilinks()):
        target = str(link.title).strip().casefold()
        if target.startswith(FILE_PREFIXES):
            try:
                parsed.remove(link)
            except ValueError:
                pass
    for tag in list(parsed.filter_tags()):
        if str(tag.tag).casefold() in SKIP_TAGS:
            try:
                parsed.remove(tag)
            except ValueError:
                pass
    for template in list(parsed.filter_templates()):
        name = str(template.name).strip().casefold()
        if name in SKIP_TEMPLATES or name.startswith("numberof"):
            try:
                parsed.remove(template)
            except ValueError:
                pass
    plain_text = parsed.strip_code(normalize=True, collapse=True)
    plain_text = unescape(plain_text).replace("\xa0", " ")
    plain_text = re.sub(r"<[^>]+>", " ", plain_text)
    plain_text = re.sub(r"(?i)__[a-z]+__", " ", plain_text)
    plain_text = plain_text.replace("'''", "").replace("''", "")
    plain_text = re.sub(r"\(\s*age\s*\)", " ", plain_text, flags=re.I)
    plain_text = re.sub(r"\[\s*citation needed\s*\]", " ", plain_text, flags=re.I)
    plain_text = re.sub(r"\s+", " ", plain_text).strip()
    plain_text = re.sub(r"\s+([,.;:!?])", r"\1", plain_text)
    plain_text = re.sub(r"\s*pages article pencil edits users users\s*$", "", plain_text, flags=re.I)
    if re.search(r"currently have edits to articles and images as of", plain_text, re.I) and not re.search(
        r"currently have \d", plain_text, re.I
    ):
        plain_text = re.sub(
            r"\s*We currently have edits to articles and images as of on Shaniapedia\.\s*",
            " ",
            plain_text,
            flags=re.I,
        ).strip()
    if plain_text.casefold().startswith("redirect "):
        return ""
    return plain_text


def usable_description(text: str, title: str = "") -> bool:
    value = (text or "").strip()
    if not value or value.endswith(("...", "…")):
        return False
    if title and value.casefold() == title.casefold():
        return False
    folded = value.casefold()
    if folded.startswith("redirect ") or folded in PLACEHOLDER_DESCRIPTIONS:
        return False
    if "•••" in value or "template:" in folded:
        return False
    if any(marker in folded for marker in CHROME_MARKERS):
        return False
    if re.search(r"(?i)thumb\||\|-\||\[\[|\{\{|<[^>]+>|'''", value):
        return False
    return bool(re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ가-힣]", value))


def page_description(page: dict) -> str:
    if page.get("redirect"):
        return ""
    title = page.get("title") or ""
    intro = introductory_text(page.get("wikitext") or "", title)
    if usable_description(intro, title):
        return intro
    fallback = re.sub(r"\s+", " ", (page.get("fandomdescription") or "").replace("\xa0", " ")).strip()
    if usable_description(fallback, title):
        return fallback
    return ""


def iri_token(value: str) -> str:
    text = display_text(value).replace("\r", " ").replace("\n", " ").replace("\t", " ")
    text = re.sub(r" +", " ", text).strip()
    return text.replace("/", "--")


def blank(value: str) -> bool:
    return plain(value).casefold() in EMPTY


def unmatched_trailing_quote(value: str) -> str | None:
    text = (value or "").strip()
    if text.endswith('"') and text.count('"') % 2 == 1:
        stripped = text[:-1].rstrip()
        return stripped or None
    if text.endswith("”") and text.count("“") < text.count("”"):
        stripped = text[:-1].rstrip()
        return stripped or None
    return None


def split_outside_parens(text: str) -> list[str]:
    output: list[str] = []
    buffer: list[str] = []
    paren = 0
    link = 0
    template = 0
    index = 0
    while index < len(text):
        if text.startswith("[[", index):
            link += 1
            buffer.append("[[")
            index += 2
            continue
        if text.startswith("]]", index) and link:
            link -= 1
            buffer.append("]]")
            index += 2
            continue
        if text.startswith("{{", index):
            template += 1
            buffer.append("{{")
            index += 2
            continue
        if text.startswith("}}", index) and template:
            template -= 1
            buffer.append("}}")
            index += 2
            continue
        character = text[index]
        if character == "(":
            paren += 1
        elif character == ")" and paren:
            paren -= 1
        if character == "," and paren == 0 and link == 0 and template == 0:
            part = "".join(buffer).strip()
            if part:
                output.append(part)
            buffer = []
            index += 1
            continue
        buffer.append(character)
        index += 1
    part = "".join(buffer).strip()
    if part:
        output.append(part)
    return output


YEAR_ANNOTATION_RE = re.compile(r"^\(\s*\d{4}(?:\s*[-–]\s*\d{2,4})?\s*\)$")


def chronology_text(value: str) -> str:
    kept = [part for part in chunks(value) if not YEAR_ANNOTATION_RE.match(plain(part))]
    return "\n".join(kept)


def chunks(value: str, commas: bool = False) -> list[str]:
    text = re.sub(r"<br\s*/?>", "\n", value or "", flags=re.I)
    text = text.replace("<br<", "\n").replace("<BR<", "\n")
    text = text.replace("{{•}}", "\n").replace("•", "\n").replace("·", "\n").replace("⋅", "\n")
    parts = [part.strip() for part in re.split(r"\n+|\*", text) if part.strip()]
    if not commas:
        return [part for part in parts if not blank(part)]
    output: list[str] = []
    for part in parts:
        output.extend(split_outside_parens(part))
    return [part for part in output if not blank(part)]


CREDIT_NOTE = re.compile(
    r"\s*(?:"
    r"\((?:m\.|div\.|divorced|all tracks|tracks?|exec\.?)[^)]*\)"
    r"|\([\"“][^)\"”]+[\"”]\)"
    r"|\(\d{4}\s*[-–]\s*(?:\d{4}|present|current)\)"
    r")",
    re.I,
)


def date_only(value: str) -> bool:
    text = re.sub(r"\s+", " ", plain(value)).strip(" .,;)")
    text = text.replace("\u200b", "")
    if not text or not find_date(text):
        return False
    rest = re.sub(
        r"\d{4}-\d{2}-\d{2}|\d{4}-\d{2}|[A-Za-z]+\.?\s+\d{1,2},?\s+\d{4}|[A-Za-z]+\.?\s+\d{1,2}|[A-Za-z]+\.?\s+\d{4}|\d{4}",
        " ",
        text,
    )
    return re.sub(r"[\s,.\-–/()]+", "", rest) == ""


def described_as_group(text: str, name: str) -> bool:
    cleaned = plain(name)
    if not cleaned or not re.search(r"[^\W\d_]", cleaned, re.U):
        return False
    return bool(re.search(rf"\b(?:band|group|duo)\s+{re.escape(cleaned)}\b", text or "", re.I))


def person_name(value: str) -> str | None:
    text = plain(value).replace("\u200b", "").replace("\u200c", "").replace("\ufeff", "")
    text = CREDIT_NOTE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" .,;/")
    if not text or blank(text) or date_only(text) or "<" in text:
        return None
    if not re.search(r"[^\W\d_]", text, re.U):
        if re.fullmatch(r"\d{1,3}", text):
            return text
        return None
    return text


def script_lang(text: str) -> str | None:
    hangul = re.search(r"[\uac00-\ud7af]", text)
    kana = re.search(r"[\u3040-\u30ff]", text)
    thai = re.search(r"[\u0e00-\u0e7f]", text)
    latin = re.search(r"[A-Za-z]", text)
    scripts = [code for code, present in (("ko", hangul), ("ja", kana), ("th", thai)) if present]
    if len(scripts) == 1 and not latin:
        return scripts[0]
    return None


def name_lang(text: str, hint: str | None = None) -> str:
    script = script_lang(text)
    if hint:
        hint = hint.replace("_", "-")
        if script and script != hint.split("-")[0]:
            return script
        return hint
    return script or "und"


def name_literals(text: str, hint: str | None = None) -> list[tuple[str, str]]:
    cleaned = display_text(text).replace("\u200b", "").strip()
    if not cleaned or blank(cleaned):
        return []
    if hint and hint.replace("_", "-").split("-")[0] == "ko" and re.search(r"[\uac00-\ud7af]", cleaned):
        whole = re.sub(r"\s+", " ", cleaned).strip()
        if whole.startswith("(") and whole.endswith(")"):
            whole = whole[1:-1].strip()
        return [(whole, hint.replace("_", "-"))]
    hangul = re.findall(r"[\uac00-\ud7af]+(?:\s+[\uac00-\ud7af]+)*", cleaned)
    rest = re.sub(r"[\uac00-\ud7af]+(?:\s+[\uac00-\ud7af]+)*", "\0", cleaned)
    if hangul:
        # Drop only the list separators left dangling by a removed Hangul name.
        rest = re.sub(r"\(\s*\0\s*[,;]\s*", "(", rest)
        rest = re.sub(r"\s*[,;]\s*\0\s*\)", ")", rest)
        rest = re.sub(r"^\s*\0\s*[,;]\s*", "", rest)
        rest = re.sub(r"\s*[,;]\s*\0\s*$", "", rest)
        rest = rest.replace("\0", " ")
    rest = re.sub(r"\(\s*\)", " ", rest)
    rest = re.sub(r"\s+", " ", rest).strip()
    parts: list[tuple[str, str | None]] = []
    if rest and re.search(r"[A-Za-z0-9]", rest):
        parts.append((rest, name_lang(rest, hint)))
    for token in hangul:
        parts.append((token, "ko"))
    if not parts:
        parts.append((cleaned, name_lang(cleaned, hint)))
    return list(dict.fromkeys(parts))


def lexical(obj: str) -> tuple[str, str | None]:
    body = obj[1:]
    lang = None
    if '"@' in body:
        body, lang = body.rsplit('"@', 1)
    elif body.endswith('"'):
        body = body[:-1]
    return body.replace('\\"', '"').replace("\\\\", "\\"), lang


def language_tag(value: str | None) -> str | None:
    if not value:
        return None
    tag = value.replace("_", "-")
    if re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", tag):
        return tag
    return None


def letter_scripts(text: str) -> set[str]:
    found = set()
    for char in text or "":
        if not char.isalpha():
            continue
        name = unicodedata.name(char, "")
        script = name.split(" ", 1)[0] if name else "OTHER"
        if script == "KATAKANA-HIRAGANA":
            script = "KATAKANA"
        elif script in {"FULLWIDTH", "HALFWIDTH"}:
            script = name.split(" ")[1]
        found.add(script)
    return found


def page_language(page: dict | None) -> str | None:
    return language_tag((page or {}).get("pagelanguage"))


def source_label_lang(text: str, source: str | None) -> str:
    """Language of a display label as used on its source wiki page."""
    script = script_lang(text)
    if script:
        return script
    if not source:
        return "und"
    scripts = letter_scripts(text)
    if not scripts:
        return "und"
    expected = LANGUAGE_SCRIPTS.get(source.split("-")[0].casefold(), {"LATIN"})
    if not scripts <= expected:
        return "und"
    return source


def source_literals(text: str, source: str | None) -> list[tuple[str, str]]:
    output: list[tuple[str, str]] = []
    for name, tagged in name_literals(text):
        if tagged != "und":
            output.append((name, tagged))
            continue
        note = re.search(rf"\s*\(([{NATIVE_SCRIPT_RE}][{NATIVE_SCRIPT_RE}0-9・ー\s]*)\)", name)
        if note:
            native = note.group(1).strip()
            lang = script_lang(native)
            rest = re.sub(r"\s+", " ", name[:note.start()] + name[note.end():]).strip()
            if lang and rest and letter_scripts(rest):
                output.append((rest, source_label_lang(rest, source)))
                output.append((native, lang))
                continue
        output.append((name, source_label_lang(name, source)))
    return list(dict.fromkeys(output))


VERSION_QUALIFIER_RE = re.compile(
    r"\b(?:instrumental|inst|remix|live|acoustic|demo|a cappella|sped up|slowed down|extended|"
    r"ver|version|edit|mix|cover|reprise|karaoke)\b",
    re.I,
)


def loses_qualifier(main: str, other: str) -> bool:
    """Whether a name split off the same source string drops a qualifier of the main name."""
    main = main or ""
    qualifiers = [
        match.group(1).strip()
        for match in re.finditer(r"\(([^()]+)\)", main)
        if letter_scripts(main[:match.start()]) or re.search(r"\d", main[:match.start()])
    ]
    qualifiers += [item.strip() for item in re.findall(r"\s[-–]\s(.+)$", main or "") if VERSION_QUALIFIER_RE.search(item)]
    if VERSION_MARK_RE.search(main or "") and not VERSION_MARK_RE.search(other or ""):
        return True
    return any(item and item.casefold() not in (other or "").casefold() for item in qualifiers)


def script_matches(text: str, tag: str) -> bool:
    scripts = letter_scripts(text)
    if not scripts:
        return False
    parts = tag.split("-")
    expected = None
    for part in parts[1:]:
        if part.casefold() in SCRIPT_SUBTAGS:
            expected = SCRIPT_SUBTAGS[part.casefold()]
    if expected is None:
        expected = LANGUAGE_SCRIPTS.get(parts[0].casefold())
    if expected is None:
        return len(scripts) == 1
    return scripts <= expected


def label_slot(tag: str) -> str:
    parts = tag.split("-")
    for part in parts[1:]:
        if len(part) == 4 and part.isalpha():
            return f"{parts[0].casefold()}-{part.casefold()}"
    return parts[0].casefold()


def intro_lead(wikitext: str) -> tuple[str, list[str]] | None:
    """Return the bold lead title of a page and the parentheticals that follow it."""
    parsed = mwparserfromhell.parse(lead_wikitext(wikitext))
    for template in list(parsed.filter_templates(recursive=False)):
        try:
            parsed.remove(template)
        except ValueError:
            pass
    text = re.sub(r"(?is)<ref[^>/]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", "", str(parsed))
    match = re.search(r"'''(.+?)'''", text)
    if not match:
        return None
    lead = display_text(match.group(1)).strip(" \"'“”‘’")
    rest = text[match.end():].split("\n", 1)[0]
    rest = rest.lstrip(" \t\xa0'\"“”")
    groups = []
    while rest.startswith("("):
        depth = 0
        end = None
        for index, char in enumerate(rest):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    end = index
                    break
        if end is None:
            break
        groups.append(rest[1:end])
        rest = rest[end + 1:].lstrip(" \t\xa0'\"“”")
    return lead, groups


def intro_names(wikitext: str) -> tuple[str, list[tuple[str, str]]]:
    """Native-script names given in the parenthetical after a page's lead title."""
    found = intro_lead(wikitext)
    if not found:
        return "", []
    lead, groups = found
    names: list[tuple[str, str]] = []
    for group in groups:
        body = display_text(group).replace("\xa0", " ").strip()
        marker = re.match(r"^([A-Za-z]+)\s*:\s*(.*)$", body)
        if marker:
            lang = INTRO_LANG.get(marker.group(1).casefold())
            if not lang:
                continue
            native = NATIVE_NAME_RE.match(marker.group(2).strip())
            if native and script_matches(native.group(1), lang):
                names.append((native.group(1).strip(), lang))
            continue
        native = NATIVE_NAME_RE.match(body)
        if native:
            lang = script_lang(native.group(1))
            if lang:
                names.append((native.group(1).strip(), lang))
    return lead, list(dict.fromkeys(names))


def title_qualifiers(title: str) -> list[str]:
    qualifiers = [item.strip() for item in re.findall(r"\(([^()]+)\)", title or "")]
    if re.search(r"-JP Ver\.-", title or "", re.I):
        qualifiers.append("Japanese ver.")
    return [item for item in qualifiers if item.casefold() not in TITLE_DISAMBIG]


def covers_title(title: str, lang: str) -> bool:
    """Whether a foreign-language name can stand for the whole page title."""
    for qualifier in title_qualifiers(title):
        folded = qualifier.casefold()
        version = next((code for word, code in INTRO_LANG.items() if folded.startswith(word + " ver")), None)
        if version != lang.split("-")[0]:
            return False
    return True


def lead_matches(lead: str, title: str) -> bool:
    left = fold_name(lead)
    right = fold_name(title)
    bare = fold_name(re.sub(r"\s*\([^()]*\)", "", title or ""))
    if not left:
        return False
    return left in {right, bare} or right.startswith(left + " ")


def marked_names(value: str) -> list[tuple[str, str | None, str | None]]:
    output = []
    for part in re.split(r"<br\s*/?>|\n", value or "", flags=re.I):
        flag = re.search(r"\{\{\s*Flags\s*\|\s*([^}|]+)", part, re.I)
        lang = FLAG_LANG.get(flag.group(1).strip().casefold()) if flag else None
        kind = None
        if re.search(r"legal name", part, re.I):
            kind = "legal"
        elif re.search(r"birth name", part, re.I):
            kind = "birth"
        text = re.sub(r"\((?:legal|birth) name\)", "", plain(part), flags=re.I).strip()
        if text and not blank(text):
            output.append((text, lang, kind))
    return output


def find_date(value: str) -> tuple[str, str] | None:
    text = plain(value)
    text = re.sub(r"\([^)]*\)", " ", text)
    patterns = (
        r"\d{4}-\d{2}-\d{2}",
        r"\d{4}-\d{2}",
        r"[A-Za-z]+\.?\s+\d{1,2},?\s+\d{4}",
        r"[A-Za-z]+\.?\s+\d{4}",
        r"[A-Za-z]+\.?\s+\d{1,2}",
        r"\d{4}",
    )
    for pattern in patterns:
        found = re.search(pattern, text)
        if found:
            parsed = one_date(found.group(0))
            if parsed:
                return parsed
    return None


def one_date(value: str) -> tuple[str, str] | None:
    text = plain(value)
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text or text.casefold() in EMPTY or re.search(r"\d{4}\s*[-–/]\s*\d{4}", text):
        return None
    if re.search(r"present|current|tba|\?\?\?", text, re.I):
        return None
    full = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
    if full:
        return text, XSD + "date"
    year_month = re.fullmatch(r"(\d{4})-(\d{2})", text)
    if year_month:
        return text, XSD + "gYearMonth"
    year = re.fullmatch(r"(\d{4})", text)
    if year:
        return text, XSD + "gYear"
    written = re.fullmatch(r"([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", text)
    if written and written.group(1).casefold() in MONTHS:
        month = MONTHS[written.group(1).casefold()]
        return f"{int(written.group(3)):04d}-{month:02d}-{int(written.group(2)):02d}", XSD + "date"
    month_year = re.fullmatch(r"([A-Za-z]+)\.?\s+(\d{4})", text)
    if month_year and month_year.group(1).casefold() in MONTHS:
        month = MONTHS[month_year.group(1).casefold()]
        return f"{int(month_year.group(2)):04d}-{month:02d}", XSD + "gYearMonth"
    month_day = re.fullmatch(r"([A-Za-z]+)\.?\s+(\d{1,2})", text)
    if month_day and month_day.group(1).casefold() in MONTHS:
        month = MONTHS[month_day.group(1).casefold()]
        return f"--{month:02d}-{int(month_day.group(2)):02d}", XSD + "gMonthDay"
    return None


def split_languages(value: str) -> list[str]:
    found = []
    for part in re.split(r"\n+|,|&|•|\band\b", value, flags=re.I):
        name = part.strip(" *-()").strip()
        if name and not blank(name) and not re.search(r"subtitle", name, re.I):
            found.append(name)
    return list(dict.fromkeys(found))


def language_values(value: str) -> tuple[list[str], list[str]]:
    text = plain(value)
    subtitles: list[str] = []
    kept: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if re.search(r"subtitle", line, re.I):
            paren = re.search(r"\(([^)]*\bsubtitles?\b[^)]*)\)", line, re.I)
            before = line[: paren.start()].strip() if paren else ""
            inside = paren.group(1) if paren else line
            inside = re.sub(r"\b(?:with\s+)?subtitles?(?:\s+available)?(?:\s+in)?\b", " ", inside, flags=re.I)
            inside_langs = split_languages(inside)
            if inside_langs:
                if before:
                    kept.append(before)
                subtitles.extend(inside_langs)
            else:
                subtitles.extend(split_languages(before or line))
            continue
        kept.append(line)
    originals = []
    for line in kept:
        originals.extend(split_languages(line))
    return list(dict.fromkeys(originals)), list(dict.fromkeys(subtitles))


def verified_pageimage(page: dict) -> str | None:
    info = page.get("pageimage")
    if not isinstance(info, dict):
        return None
    url = str(info.get("original_url") or "").strip()
    if not url.startswith("https://"):
        return None
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = unquote(parsed.path).lower()
    if "/wiki/" in path:
        return None
    image_path = any(
        path.endswith(ext) or f"{ext}/" in path
        for ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg")
    )
    if not image_path:
        return None
    name = str(info.get("name") or "").replace(" ", "_")
    if name and name.casefold() not in unquote(url).replace(" ", "_").casefold():
        return None
    width = info.get("original_width")
    height = info.get("original_height")
    if width is not None and (not isinstance(width, int) or width <= 0):
        return None
    if height is not None and (not isinstance(height, int) or height <= 0):
        return None
    return url


IMAGE_CACHE = ROOT / ".cache" / "resolved-images.json"
USER_AGENT = "Contrepoint/1.0 (+https://github.com/erdemonal/contrepoint)"
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg")


def direct_image_url(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = unquote(parsed.path).lower()
    if "/wiki/" in path:
        return False
    image_path = any(path.endswith(ext) or f"{ext}/" in path for ext in IMAGE_EXTENSIONS)
    if host == "static.wikia.nocookie.net" or host.endswith(".wikia.nocookie.net"):
        return image_path
    if host == "upload.wikimedia.org":
        return path.endswith(IMAGE_EXTENSIONS)
    return path.endswith(IMAGE_EXTENSIONS)


def load_image_cache() -> dict[str, str]:
    if not IMAGE_CACHE.exists():
        return {}
    try:
        data = json.loads(IMAGE_CACHE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def save_image_cache(cache: dict[str, str]) -> None:
    IMAGE_CACHE.parent.mkdir(parents=True, exist_ok=True)
    IMAGE_CACHE.write_text(json.dumps(cache, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def wiki_file_title(name: str) -> str:
    title = name.replace("_", " ").strip()
    if title.lower().startswith("file:"):
        title = title[5:].strip()
    return title


def resolve_wiki_file(api: str, name: str, cache: dict[str, str]) -> str | None:
    title = wiki_file_title(name)
    if not title:
        return None
    key = f"imageinfo:{api}|File:{title}"
    if key in cache:
        return cache[key] or None
    query = urlencode({
        "action": "query",
        "format": "json",
        "titles": f"File:{title}",
        "prop": "imageinfo",
        "iiprop": "url",
    })
    request = Request(f"{api}?{query}", headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        cache[key] = ""
        return None
    pages = ((payload.get("query") or {}).get("pages") or {}).values()
    for page in pages:
        info = (page.get("imageinfo") or [None])[0]
        if not isinstance(info, dict):
            continue
        url = info.get("url")
        if isinstance(url, str) and direct_image_url(url):
            cache[key] = url
            return url
    cache[key] = ""
    return None


def resolve_commons_image(url: str, cache: dict[str, str]) -> str | None:
    if url in cache:
        return cache[url] or None
    parsed = urlparse(url)
    name = unquote(parsed.path.rsplit("/", 1)[-1])
    if name.lower().startswith("file:"):
        name = name[5:]
    request = Request(
        "https://commons.wikimedia.org/wiki/Special:FilePath/" + quote(name),
        headers={"User-Agent": USER_AGENT},
        method="HEAD",
    )
    try:
        with urlopen(request, timeout=30) as response:
            final = response.geturl().split("?", 1)[0]
            content_type = response.headers.get("Content-Type", "")
    except Exception:
        cache[url] = ""
        return None
    if direct_image_url(final) and content_type.startswith("image/"):
        cache[url] = final
        return final
    cache[url] = ""
    return None


def external_target(value: str) -> bool:
    text = plain(value)
    return bool(re.match(r"^(?:https?:|w:|wikipedia:|wp:)", text, re.I))


def mb_artist_class(kind: str | None) -> str:
    if kind == "Person":
        return SCHEMA + "Person"
    if kind == "Group":
        return SCHEMA + "MusicGroup"
    return SCHEMA + "Thing"


def minute_duration(value: str) -> str | None:
    text = plain(value)
    if re.search(r"\d+\s*[-–]\s*\d+", text):
        return None
    hours = re.search(r"(\d+)\s*hours?", text, re.I)
    minutes = re.search(r"(\d+)\s*minutes?", text, re.I)
    if not hours and not minutes:
        return None
    body = ""
    if hours:
        body += f"{int(hours.group(1))}H"
    if minutes:
        body += f"{int(minutes.group(1))}M"
    return "PT" + body


def leading_count(value: str) -> str | None:
    match = re.match(r"(\d+)", plain(value))
    return match.group(1) if match else None


def date_bounds(value: str) -> tuple[tuple[str, str], tuple[str, str]] | None:
    value = re.sub(r"<ref\b[^>]*>.*?(?:</ref>|$)", " ", value or "", flags=re.I | re.S)
    text = re.sub(r"\s+", " ", plain(value))
    parts = re.split(r"\s*[–—-]\s*", text)
    if len(parts) != 2:
        return None
    start = one_date(parts[0])
    end = one_date(parts[1])
    if start and start[1].endswith("gMonthDay") and end and end[1].endswith("#date"):
        start = (end[0][:4] + start[0][1:], XSD + "date")
    if start and end:
        return start, end
    return None


def span_text(value: str) -> str | None:
    text = plain(value)
    if re.search(r"\d{4}\s*[-–/]\s*(?:\d{4}|present|current)", text, re.I):
        return re.sub(r"\s+", " ", text).strip()
    return None


def durations(value: str) -> list[str]:
    output = []
    for match in re.finditer(r"(?:(\d+):)?(\d+):(\d{2})", plain(value)):
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2))
        seconds = int(match.group(3))
        body = ""
        if hours:
            body += f"{hours}H"
        if minutes or hours:
            body += f"{minutes}M"
        body += f"{seconds}S"
        duration = "PT" + body
        if duration not in output:
            output.append(duration)
    return output


def versioned_durations(value: str) -> list[tuple[str, str | None]]:
    output = []
    seen = set()
    for match in re.finditer(r"(?:(\d+):)?(\d+):(\d{2})(?:\s*\(([^)]+)\))?", plain(value)):
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2))
        seconds = int(match.group(3))
        body = ""
        if hours:
            body += f"{hours}H"
        if minutes or hours:
            body += f"{minutes}M"
        body += f"{seconds}S"
        item = ("PT" + body, plain(match.group(4)) if match.group(4) else None)
        if item not in seen:
            seen.add(item)
            output.append(item)
    return output


FORMAT_NOTE = re.compile(
    r"\b(?:digital|physical|download|streaming|cd|vinyl|cassette|nfc|member editions?)\b",
    re.I,
)


def format_note(note: str | None) -> bool:
    return bool(FORMAT_NOTE.search(plain(note or "")))


def combined_note(note: str | None) -> bool:
    text = plain(note or "").casefold()
    return " and " in text or "&" in text


def version_key(note: str | None) -> str | None:
    text = plain(note or "").casefold()
    if not text or format_note(text) or combined_note(text) or "video" in text:
        return None
    if "blue" in text:
        return "blue"
    if "green" in text:
        return "green"
    if "red" in text:
        return "red"
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or None


def remix_slot(title: str, remix_count: int) -> str:
    if remix_count <= 1:
        return "remix"
    marked = re.search(r"\(([^)]*\bremix\b[^)]*)\)", title or "", re.I)
    text = plain(marked.group(1) if marked else title).casefold()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "remix"


def duration_seconds(value: str) -> int | None:
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    if not match:
        return None
    return int(match.group(1) or 0) * 3600 + int(match.group(2) or 0) * 60 + int(match.group(3) or 0)


VERSION_NOTE = re.compile(
    r"\s*\((?:red(?:\s+version)?|green(?:\s+version)?|blue(?:\s+version)?|live\b[^)]*|feat\.?[^)]*|featuring[^)]*|sowatt[^)]*|the simon[^)]*)\)\s*$",
    re.I,
)
SINGLE_TEMPLATES = {"single", "song/single", "infobox single", "infobox single/song"}


def base_title(title: str) -> str:
    current = title.strip()
    while current:
        cleaned = VERSION_NOTE.sub("", current).strip()
        if not cleaned or cleaned == current:
            return current
        current = cleaned
    return title.strip()


def edition_lists(wikitext: str) -> list[tuple[str, list[tuple[str, int | None, str | None]]]]:
    body = listing_body(wikitext)
    parts = re.split(r"'''([^']+)'''", body)
    if len(parts) < 3:
        return []
    found = []
    for index in range(1, len(parts), 2):
        name = plain(parts[index])
        block = parts[index + 1] if index + 1 < len(parts) else ""
        tracks = []
        for line in block.splitlines():
            line = line.strip()
            if not line.startswith("#"):
                continue
            quoted = re.search(r'"([^"]+)"', line) or re.search(r'#\s*"([^"\n]+?)\s+[–-]\s*\d+:\d{2}', line)
            if not quoted:
                continue
            raw_title = quoted.group(1)
            linked = wikilinks(line)
            if linked and re.match(r"\[https?://", raw_title.strip()):
                title = display_text(linked[0][1] or linked[0][0])
            else:
                title = display_text(raw_title)
            if not title or not re.search(r"[A-Za-z]", title):
                continue
            note = None
            after = re.search(r'"[^"]*"\s*\(([^)]+)\)', line)
            if after:
                note = plain(after.group(1))
            else:
                inner = re.search(r"\(([^)]+)\)\s*$", title)
                if inner:
                    note = plain(inner.group(1))
            tracks.append((title, clock_seconds(line), note))
        if name and tracks:
            found.append((name, tracks))
    return found


TRACK_NOTE_RE = re.compile(
    r"(?:\"|\]\])\s*(?:<br\s*/?>\s*)?\(([^)]*(?:instrumental|inst\.?|remix|live|acoustic|demo|a cappella|sped up|slowed down|extended)[^)]*)\)",
    re.I,
)
UNQUOTED_TRACK_RE = re.compile(
    r"^[|!]\s*\[\[[^\]]+\]\](?:\s*(?:\{\{[^{}]+\}\}|<[^>]+>|\([^)]+\)|\[\[[^\]]+\]\]))*\s*$"
)
TRAILING_VERSION_RE = re.compile(
    r"\s*\((?:[^)]*(?:instrumental|inst\.?|remix|live|acoustic|demo|a cappella|sped up|slowed down|extended)[^)]*)\)\s*$",
    re.I,
)


def annotated_track_title(title: str, line: str) -> str:
    match = TRACK_NOTE_RE.search(line or "")
    if not match:
        return title
    note = plain(match.group(1))
    if note and note.casefold() not in title.casefold():
        return f"{title} ({note})"
    return title


def listing_track_title(line: str) -> str:
    linked = re.search(r"\[\[(?:[^\]|]+\|)?([^\]]+)\]\]", line)
    quoted = re.search(r'"([^"]{1,140})"', line)
    title = ""
    if linked:
        title = search_name(linked.group(1))
    elif quoted:
        title = search_name(quoted.group(1))
    if title and normalize_name(title) not in {"title", "no", "length", "col"} and re.search(r"[A-Za-z\uac00-\ud7af]", title):
        return annotated_track_title(title, line)
    return ""


CREDIT_SCOPE_RE = re.compile(
    r"""\s*\(\s*(?:
        (?P<all>all\s+tracks)
        | (?P<track>tracks?\s*(?P<numbers>\d+(?:\s*(?:,|and|&)\s*\d+)*))
        | ["“](?P<title>[^"”]+)["”]
    )\s*\)\s*$""",
    re.I | re.X,
)


def credit_scope(line: str) -> tuple[str, dict[str, object]]:
    text = (line or "").strip()
    match = CREDIT_SCOPE_RE.search(text)
    if not match:
        return text, {}
    names = text[: match.start()].strip(" ,;")
    if match.group("all"):
        return names, {"all": True}
    if match.group("numbers"):
        numbers = [int(item) for item in re.findall(r"\d+", match.group("numbers"))]
        return names, {"tracks": numbers}
    title = plain(match.group("title") or "")
    return names, {"title": title} if title else {}


def listing_track_link(line: str) -> str | None:
    links = entity_wikilinks(line)
    if not links:
        return None
    target = local_title(links[0][0]).split("#", 1)[0].strip()
    return target or None


def primary_listing_tracks(wikitext: str) -> list[tuple[str, str | None]]:
    tracks: list[tuple[str, str | None]] = []
    pending: tuple[str, str | None] | None = None
    started = False

    def flush_pending() -> None:
        nonlocal pending
        if pending:
            tracks.append(pending)
            pending = None

    for raw in listing_body(wikitext).splitlines():
        line = raw.strip()
        title = listing_track_title(line)
        header = bool(
            EDITION_BREAK_RE.search(line)
            and (line.startswith("!") or "colspan" in line.casefold() or line.startswith("|+"))
            and not title
        )
        if header and (tracks or pending):
            flush_pending()
            break
        if line.startswith("|}"):
            flush_pending()
            break
        if not line.startswith(("|", "!", "#")):
            continue
        title_cell = bool(re.search(r'\|"[^"]', line) or re.match(r'#\s*"', line) or UNQUOTED_TRACK_RE.match(line))
        if any(token in line.casefold() for token in ("scope=", "style=", "width:", "colspan=")) and "[[" not in line and not title:
            continue
        if not title_cell:
            continue
        if title:
            flush_pending()
            pending = (title, listing_track_link(line))
            started = True
    flush_pending()
    if not started:
        return []
    return tracks


def listing_sections(wikitext: str) -> list[tuple[str, list[tuple[str, int | None]]]]:
    sections: list[tuple[str, list[tuple[str, int | None]]]] = []
    tracks: list[tuple[str, int | None]] = []
    pending: list | None = None
    section = ""

    def flush_pending() -> None:
        nonlocal pending
        if pending:
            tracks.append((pending[0], pending[1]))
            pending = None

    def flush_section() -> None:
        nonlocal tracks, section
        flush_pending()
        if tracks:
            sections.append((section, tracks))
        tracks = []

    for raw in listing_body(wikitext).splitlines():
        line = raw.strip()
        title = listing_track_title(line)
        header = bool(
            EDITION_BREAK_RE.search(line)
            and (line.startswith("!") or "colspan" in line.casefold() or line.startswith("|+"))
            and not title
        )
        if header and (tracks or pending or sections):
            flush_section()
            caption = line.rsplit("|", 1)[-1] if "|" in line else line
            section = plain(re.sub(r"<[^>]+>", " ", caption)).strip(" |!") or "Edition"
            continue
        if line.startswith("|}"):
            flush_section()
            if sections:
                break
            continue
        if not line.startswith(("|", "!", "#")):
            continue
        title_cell = bool(re.search(r'\|"[^"]', line) or re.match(r'#\s*"', line) or UNQUOTED_TRACK_RE.match(line))
        bare_duration = bool(re.fullmatch(r"\|+\s*\d+:\d{2}(?:/\d+:\d{2})*\s*", line))
        if any(token in line.casefold() for token in ("scope=", "style=", "width:", "colspan=")) and "[[" not in line and not title:
            continue
        if not title_cell and not bare_duration:
            continue
        seconds = clock_seconds(line)
        if title:
            flush_pending()
            pending = [title, seconds]
        elif pending and pending[1] is None and seconds is not None and not title:
            pending[1] = seconds
    flush_section()
    return sections


def expanded_fields(node: object) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    if isinstance(node, list):
        node = node[0] if node else None

    def linked(value: str) -> str:
        def anchor(match: re.Match[str]) -> str:
            target = decode_wiki_target(match.group(1))
            label = plain(match.group(2)) or target.split("#", 1)[0]
            if fold_name(label) == fold_name(target.split("#", 1)[0]) and "#" not in target:
                return f"[[{target}]]"
            return f"[[{target}|{label}]]"

        return re.sub(
            r'<a\b[^>]*href="/wiki/([^"]+)"[^>]*>(.*?)</a>',
            anchor,
            value,
            flags=re.I | re.S,
        )

    def walk(item: object) -> None:
        if isinstance(item, dict):
            data = item.get("data")
            if item.get("type") == "data" and isinstance(data, dict):
                source = str(data.get("source") or "").strip().casefold()
                value = data.get("value")
                if isinstance(value, str):
                    value = re.sub(
                        r'<span\b[^>]*class="[^"]*flag-icon[^"]*"[^>]*>.*?</span>',
                        " ",
                        value,
                        flags=re.I | re.S,
                    )
                if source and isinstance(value, str) and not source.startswith("current") and plain(value):
                    found.setdefault(source, []).append(linked(value))
            for value in item.values():
                walk(value)
        elif isinstance(item, list):
            for value in item:
                walk(value)

    walk(node)
    return found


def duration_ms(value: int | None) -> str | None:
    if value is None:
        return None
    milliseconds = int(value)
    if milliseconds < 0:
        return None
    seconds, milli = divmod(milliseconds, 1000)
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    second = f"{secs}.{milli:03d}".rstrip("0").rstrip(".") if milli else str(secs)
    body = ""
    if hours:
        body += f"{hours}H"
    if minutes or hours:
        body += f"{minutes}M"
    body += f"{second}S"
    return "PT" + body


def quantity(value: str) -> tuple[str, str] | None:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(cm|kg|mm|m|lb|lbs|ft)", plain(value).casefold())
    if not match:
        return None
    return match.group(1), match.group(2)


def template_name(name: str) -> str:
    text = re.sub(r"^template:", "", str(name).strip(), count=1, flags=re.I)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return re.sub(r"[\s_]+", " ", text).casefold().strip()


def template_defaults(wikitext: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    pattern = re.compile(
        r"<data[^>]*>\s*<label>(.*?)</label>\s*<default>(.*?)</default>",
        re.I | re.S,
    )
    for label, default in pattern.findall(wikitext):
        name = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", label))).strip().casefold()
        if name and default.strip():
            found.setdefault(name, []).append(default.strip())
    return found


def templates_of(wikitext: str, recursive: bool = False) -> list[tuple[str, dict[str, list[str]]]]:
    parsed = mwparserfromhell.parse(wikitext or "")
    found = []
    for template in parsed.filter_templates(recursive=recursive):
        params: dict[str, list[str]] = {}
        for param in template.params:
            key = str(param.name).strip().casefold()
            params.setdefault(key, []).append(str(param.value))
        found.append((template_name(template.name), params))
    return found


def kind_of(name: str) -> str | None:
    if name in TEMPLATE_KIND:
        return TEMPLATE_KIND[name]
    compact_name = name.replace(" ", "")
    for candidate, kind in TEMPLATE_KIND.items():
        if candidate.replace(" ", "") == compact_name:
            return kind
    return None


def page_kind(names: list[str]) -> str | None:
    found = {kind for name in names if (kind := kind_of(name))}
    for kind in KIND_ORDER:
        if kind in found:
            return kind
    return None


def published_identifier_kind(names: list[str], kind: str) -> str:
    historical = [name for name in names if name.replace(" ", "") != "company"]
    published = page_kind(historical) or "page"
    if kind == "org" and published == "page":
        return "page"
    return kind


def wording_of(fragment: str) -> str:
    text = re.sub(r"</?poem[^>]*>", "", fragment or "", flags=re.I)
    parsed = mwparserfromhell.parse(text)
    parts: list[str] = []

    def walk(code) -> None:
        for node in list(code.nodes):
            if isinstance(node, mwparserfromhell.nodes.Template):
                if template_name(node.name) == "color lyrics" and node.has("2"):
                    line = plain(str(node.get("2").value))
                    if line:
                        parts.append(line)
                continue
            if isinstance(node, mwparserfromhell.nodes.Tag) and getattr(node, "contents", None) is not None:
                walk(node.contents)
                continue
            line = plain(str(node))
            if line:
                parts.append(line)

    walk(parsed)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(parts)).strip()


def credit_text(credits: list[dict]) -> str:
    return "".join((item.get("name") or "") + (item.get("joinphrase") or "") for item in credits).strip()


class Builder:
    def __init__(self) -> None:
        self.graph = Graph()
        self.pages: dict[tuple[str, int], dict] = {}
        self.by_exact: dict[tuple[str, str], int] = {}
        self.by_fold: dict[tuple[str, str], list[int]] = {}
        self.page_text = ""
        self.current_page: tuple[str, int] | None = None
        self.nodes: dict[tuple[str, int], dict[str, str]] = {}
        self.kinds: dict[tuple[str, int], str] = {}
        self.identifier_kinds: dict[tuple[str, int], str] = {}
        self.person_names: dict[tuple[str, str], set[int]] = {}
        self.work_titles: dict[str, list[tuple[str, int]]] = {}
        self.named: dict[tuple[str, str, str], str] = {}
        self.works: set[str] = set()
        self.recordings: set[str] = set()
        self.albums: set[str] = set()
        self.recording_work: dict[str, str] = {}
        self.matched_recordings: set[str] = set()
        self.version_recordings: dict[tuple[str, int, str], str] = {}
        self.pending_combined: list[tuple[str, dict, dict[str, str], str, str]] = []
        self.media: dict[tuple[str, str], str] = {}
        self.image_cache = load_image_cache()
        self.defaults: dict[tuple[str, str], dict[str, list[str]]] = {}
        self.linked_releases: set[str] = set()
        self.display_labels: dict[str, dict[str, tuple[int, str]]] = {}
        self.wiki_languages: dict[str, str | None] = {}

    def representative_image(self, url: str) -> str | None:
        if direct_image_url(url):
            return url
        parsed = urlparse(url)
        path = unquote(parsed.path)
        if "/wiki/" not in path:
            return None
        title = path.split("/wiki/", 1)[1]
        if title.casefold().startswith("file:"):
            title = title[5:]
        key = title.replace("_", " ").casefold()
        for wiki in WIKIS:
            found = self.media.get((wiki, key))
            if found and direct_image_url(found):
                return found
        if parsed.netloc.lower() == "commons.wikimedia.org":
            return resolve_commons_image(url, self.image_cache)
        return None

    def add(self, subject: str, predicate: str, obj: str | None) -> None:
        self.graph.add(subject, predicate, obj)

    def typ(self, subject: str, type_iri: str) -> None:
        self.add(subject, RDF_TYPE, type_iri)

    def add_name(self, subject: str, predicate: str, text: str, lang: str | None = None) -> None:
        for name, tagged in name_literals(text, lang):
            self.add(subject, predicate, literal(name, tagged or "und"))

    def label(self, subject: str, text: str, lang: str | None = None) -> None:
        self.add_name(subject, SCHEMA + "name", text, lang)
        self.offer_split_labels(subject, name_literals(text, lang))

    def source_label(self, subject: str, text: str, source: str | None) -> None:
        parts = source_literals(text, source)
        for name, tagged in parts:
            self.add(subject, SCHEMA + "name", literal(name, tagged))
        self.offer_split_labels(subject, parts)

    def offer_split_labels(self, subject: str, parts: list[tuple[str, str]]) -> None:
        for index, (name, tagged) in enumerate(parts):
            if index and loses_qualifier(parts[0][0], name):
                continue
            self.offer_label(subject, name, tagged or "und", 0)

    def offer_label(self, subject: str, name: str, lang: str, rank: int) -> None:
        if not subject.startswith(CP + "id/") or not name:
            return
        slots = self.display_labels.setdefault(subject, {})
        slot = label_slot(lang)
        current = slots.get(slot)
        if current is None or rank < current[0]:
            slots[slot] = (rank, literal(name, lang))

    def wiki_language(self, wiki: str) -> str | None:
        if wiki not in WIKIS:
            return None
        if self.current_page and self.current_page[0] == wiki:
            return page_language(self.pages.get(self.current_page))
        if wiki not in self.wiki_languages:
            found = {page_language(page) for (name, _), page in self.pages.items() if name == wiki}
            self.wiki_languages[wiki] = found.pop() if len(found) == 1 else None
        return self.wiki_languages[wiki]

    def derive(self, subject: str, source: str) -> None:
        self.typ(subject, PROV + "Entity")
        self.add(subject, PROV + "wasDerivedFrom", source)

    def ensure_named(self, wiki: str, name: str, type_iri: str) -> str:
        key = (wiki, type_iri, iri_token(name).casefold())
        if key not in self.named:
            iri = local("name", wiki, type_iri.rsplit("/", 1)[-1], iri_token(name))
            self.named[key] = iri
            self.typ(iri, type_iri)
            self.source_label(iri, display_text(name), self.wiki_language(wiki))
            source = self.wiki_base(wiki) if wiki in WIKIS else "https://musicbrainz.org/"
            self.typ(source, PROV + "Entity")
            self.derive(iri, source)
        return self.named[key]

    def wiki_base(self, wiki: str) -> str:
        page = next(item for (name, _), item in self.pages.items() if name == wiki)
        return page["url"].split("/wiki/", 1)[0] + "/"

    def lookup_title(self, wiki: str, title: str) -> dict | None:
        exact = self.by_exact.get((wiki, title))
        if exact is not None:
            return self.pages[(wiki, exact)]
        candidates = [self.pages[(wiki, pageid)] for pageid in self.by_fold.get((wiki, title.casefold()), [])]
        concrete = [page for page in candidates if not page.get("redirect")]
        if len(concrete) == 1:
            return concrete[0]
        if len(candidates) == 1:
            return candidates[0]
        return None

    def page_by_title(self, wiki: str, title: str) -> dict | None:
        seen: set[str] = set()
        current = decode_wiki_target(title)
        while current not in seen:
            seen.add(current)
            page = self.lookup_title(wiki, current)
            if not page:
                return None
            if page.get("redirect") and page.get("redirect_target"):
                current = page["redirect_target"].replace("_", " ").strip()
                continue
            return page
        return None

    def page_states_length(self, recording: str) -> bool:
        cached = getattr(self, "_length_pages", None)
        if cached is None:
            cached = {}
            for (found, pageid), nodes in self.nodes.items():
                iri = nodes.get("recording")
                if not iri:
                    continue
                text = self.pages[(found, pageid)].get("wikitext") or ""
                cached[iri] = bool(re.search(r"\|\s*(?:length|runtime|running[_ ]time)\s*=\s*\S", text, re.I))
            self._length_pages = cached
        return cached.get(recording, False)

    def disambiguation_targets(self, wiki: str, page: dict):
        for name, params in templates_of(page.get("wikitext") or ""):
            if name != "disambiguation":
                continue
            for key, values in params.items():
                if not str(key).startswith("article"):
                    continue
                for value in values:
                    target = self.page_by_title(wiki, plain(value))
                    if target:
                        yield target

    def candidate_pages(self, wiki: str, title: str, name: str) -> list[dict]:
        seen: set[int] = set()
        found: list[dict] = []

        def add(page: dict | None) -> None:
            if not page or page["pageid"] in seen:
                return
            seen.add(page["pageid"])
            found.append(page)

        page = self.page_by_title(wiki, title)
        add(page)
        cleaned = plain(title)
        if name == "album":
            add(self.page_by_title(wiki, f"{cleaned} (album)"))
        if name in {"work", "recording"}:
            add(self.page_by_title(wiki, f"{cleaned} (song)"))
        if page:
            for target in self.disambiguation_targets(wiki, page):
                add(target)
        return found

    def existing_title(self, wiki: str, title: str, name: str) -> str | None:
        found = self.slot(wiki, title, name)
        if found:
            return found
        cleaned = unmatched_trailing_quote(title)
        if not cleaned:
            return None
        matches = []
        page = self.page_by_title(wiki, cleaned)
        if page:
            slot = self.slot(wiki, cleaned, name)
            if slot:
                matches.append(slot)
        return matches[0] if len(set(matches)) == 1 else None

    def equivalent_slot(self, wiki: str, title: str, name: str) -> str | None:
        hits: list[str] = []
        for found_wiki, pageid in self.work_titles.get(wiki, []):
            page = self.pages[(found_wiki, pageid)]
            if page.get("redirect") or not titles_equivalent(page["title"], title):
                continue
            slot = self.slot(wiki, page["title"], name)
            if slot and slot not in hits:
                hits.append(slot)
        return hits[0] if len(hits) == 1 else None

    def named_person(self, wiki: str, name: str) -> str | None:
        name = canonical_person_name(wiki, name, self.current_page)
        pageids = self.person_names.get((wiki, fold_name(name)), set())
        iris = []
        for pageid in pageids:
            slot = self.slot(wiki, self.pages[(wiki, pageid)]["title"], "artist")
            if slot and slot not in iris:
                iris.append(slot)
        return iris[0] if len(iris) == 1 else None

    def work_artist_ok(self, wiki: str, work: str, artist: str) -> bool:
        if not artist:
            return True
        wanted = self.named_person(wiki, artist) or self.slot(wiki, artist, "artist")
        if not wanted:
            return False
        artists: set[str] = set()
        for (found_wiki, pageid), nodes in self.nodes.items():
            if found_wiki != wiki or (nodes.get("work") != work and nodes.get("primary") != work):
                continue
            recording = nodes.get("recording")
            if recording:
                artists.update(obj for subject, predicate, obj in self.graph.triples if subject == recording and predicate == SCHEMA + "byArtist")
            page = self.pages[(found_wiki, pageid)]
            for _template, params in templates_of(page.get("wikitext") or ""):
                for key in ("artist", "artists", "mainartist1", "mainartist2", "main_artist"):
                    for value in params.get(key, []):
                        cleaned = strip_presentation_quotes(plain(re.sub(r"<[^>]+>", " ", value)))
                        if not cleaned:
                            continue
                        found = self.named_person(wiki, cleaned) or self.slot(wiki, cleaned, "artist")
                        if found:
                            artists.add(found)
        if wanted in artists:
            return True
        if artists or not self.current_page:
            return False
        current_wiki, current_id = self.current_page
        current = self.pages[(current_wiki, current_id)]
        for _template, params in templates_of(current.get("wikitext") or ""):
            for key in ("artist", "artists", "performer", "mainartist1"):
                for value in params.get(key, []):
                    cleaned = strip_presentation_quotes(plain(re.sub(r"<[^>]+>", " ", value)))
                    found = self.named_person(wiki, cleaned) or self.slot(wiki, cleaned, "artist") if cleaned else None
                    if found == wanted:
                        return True
        title = current.get("title") or ""
        return fold_name(artist) in fold_name(title)

    def index_entities(self) -> None:
        self.person_names = {}
        self.work_titles = {}
        for (wiki, pageid), page in self.pages.items():
            if page.get("redirect"):
                continue
            self.work_titles.setdefault(wiki, []).append((wiki, pageid))
            kind = self.kinds.get((wiki, pageid))
            if kind not in {"person", "group"}:
                continue
            names = {page["title"]}
            for _template, params in templates_of(page.get("wikitext") or ""):
                for key in ("name", "title", "title1", "alias", "aliases", "other names"):
                    for value in params.get(key, []):
                        cleaned = plain(value)
                        if cleaned:
                            names.add(cleaned)
            for name in names:
                self.person_names.setdefault((wiki, fold_name(name)), set()).add(pageid)
        artists = {item.get("id"): item for item in self.artists}
        for match in self.matches:
            if match.get("status") != "matched" or match.get("entity_type") != "artist" or not match.get("mbid"):
                continue
            artist = artists.get(match["mbid"])
            if not artist:
                continue
            names = [artist.get("name") or ""]
            for alias in artist.get("aliases") or []:
                if isinstance(alias, dict) and alias.get("name"):
                    names.append(alias["name"])
            for name in names:
                if name:
                    self.person_names.setdefault((match["wiki"], fold_name(name)), set()).add(match["pageid"])

    def track_link_target(self, page: dict, title: str) -> str | None:
        targets: list[str] = []
        for target, label in wikilinks(page.get("wikitext") or ""):
            if plain(label) != title:
                continue
            cleaned = local_title(target)
            if cleaned and cleaned not in targets:
                targets.append(cleaned)
        return targets[0] if len(targets) == 1 else None

    def slot(self, wiki: str, title: str, name: str) -> str | None:
        for page in self.candidate_pages(wiki, title, name):
            nodes = self.nodes.get((wiki, page["pageid"]), {})
            if name == "artist":
                chosen = nodes.get("person") or nodes.get("group") or nodes.get("org")
            elif name == "primary":
                chosen = nodes.get("primary")
            else:
                chosen = nodes.get(name)
            if chosen:
                return chosen
        return None

    def referents(self, wiki: str, raw: str, slot_name: str, fallback: str, commas: bool = False) -> list[str]:
        raw = expand_wiki_templates(raw)
        values = chunks(raw, commas=commas) or ([raw] if not blank(raw) else [])
        found = []
        person = fallback == SCHEMA + "Person"
        for value in values:
            links = entity_wikilinks(value)
            if not links and re.search(r"\[\[\s*(?:File|Image|Media):", value, re.I):
                remainder = plain(WIKILINK_RE.sub(" ", value))
                if not strip_presentation_quotes(remainder):
                    continue
            targets = links or [(value, value, "")]
            for target, label, fragment in targets:
                raw_text = label or target
                text = person_name(strip_presentation_quotes(raw_text)) if person else strip_presentation_quotes(plain(raw_text))
                if person and text:
                    text = canonical_person_name(wiki, text, self.current_page)
                if not text or blank(text):
                    continue
                artist_hint = ""
                lookup = text
                if slot_name == "work":
                    lookup, artist_hint = performed_parts(text)
                page_title = local_title(target).split("#", 1)[0]
                if slot_name == "album":
                    repaired = self.repaired_album_title(wiki, page_title)
                    if repaired != page_title:
                        page_title = repaired
                        lookup = repaired
                        text = repaired
                label_matches_page = titles_equivalent(lookup, page_title) or titles_equivalent(text, page_title)
                fragment_version = bool(fragment and VERSION_MARK_RE.search(fragment))
                display = text
                if fragment_version and titles_equivalent(text, page_title):
                    display = f"{page_title} ({fragment})"
                    lookup = display
                elif person:
                    display = text
                iri = None
                if not fragment_version and (not fragment or label_matches_page or titles_equivalent(plain(label), page_title)):
                    iri = (
                        self.slot(wiki, page_title, slot_name)
                        or self.slot(wiki, local_title(target), slot_name)
                    )
                if not iri and not fragment_version:
                    iri = (
                        self.slot(wiki, lookup, slot_name)
                        or self.equivalent_slot(wiki, lookup, slot_name)
                        or (self.named_person(wiki, text) if person or slot_name == "artist" else None)
                    )
                if iri and slot_name == "work" and not self.work_artist_ok(wiki, iri, artist_hint):
                    iri = None
                if iri:
                    found.append(iri)
                    continue
                if person and not person_name(display):
                    continue
                chosen = fallback
                if person and described_as_group(self.page_text, display):
                    chosen = SCHEMA + "MusicGroup"
                found.append(self.ensure_named(wiki, display, chosen))
        return list(dict.fromkeys(found))

    def repaired_album_title(self, wiki: str, title: str) -> str:
        if "}" not in (title or ""):
            return title
        left, _, right = title.partition("}")
        left, right = left.strip(), right.strip()
        if left and right and self.slot(wiki, left, "album"):
            return left
        return title

    def project_referents(self, wiki: str, raw: str) -> list[str]:
        raw = expand_wiki_templates(raw)
        values = chunks(raw) or ([raw] if not blank(raw) else [])
        found: list[str] = []
        for value in values:
            links = entity_wikilinks(value)
            targets = links or [(value, value, "")]
            for target, label, _fragment in targets:
                title = local_title(target).split("#", 1)[0]
                lookup = strip_presentation_quotes(plain(label or title or value))
                if not lookup or blank(lookup):
                    continue
                work = (
                    self.slot(wiki, title, "work")
                    or self.slot(wiki, lookup, "work")
                    or self.equivalent_slot(wiki, lookup, "work")
                )
                album = (
                    self.slot(wiki, title, "album")
                    or self.slot(wiki, lookup, "album")
                    or self.equivalent_slot(wiki, lookup, "album")
                )
                page = self.page_by_title(wiki, title) or self.page_by_title(wiki, lookup)
                kind = self.kinds.get((wiki, page["pageid"])) if page else None
                if work and (kind == "song" or not album):
                    found.append(work)
                elif album:
                    found.append(album)
        return list(dict.fromkeys(found))

    def load(self) -> None:
        for wiki in WIKIS:
            with (RAW / wiki / "pages.jsonl").open(encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    page = json.loads(line)
                    self.pages[(wiki, page["pageid"])] = page
                    self.by_exact[(wiki, page["title"])] = page["pageid"]
                    self.by_fold.setdefault((wiki, page["title"].casefold()), []).append(page["pageid"])
        with (RAW / "musicbrainz" / "matches.jsonl").open(encoding="utf-8") as handle:
            self.matches = [json.loads(line) for line in handle]
        with (RAW / "musicbrainz" / "artists.jsonl").open(encoding="utf-8") as handle:
            self.artists = [json.loads(line) for line in handle]
        primary = json.loads(PRIMARY_ALIASES.read_text(encoding="utf-8"))
        self.primary_aliases = {
            mbid: {(item["name"], item["locale"], item.get("type")) for item in items}
            for mbid, items in primary["artists"].items()
        }
        with (RAW / "musicbrainz" / "release_groups.jsonl").open(encoding="utf-8") as handle:
            self.groups = [json.loads(line) for line in handle]
        with (RAW / "musicbrainz" / "releases.jsonl").open(encoding="utf-8") as handle:
            self.releases = [json.loads(line) for line in handle]
        for wiki in WIKIS:
            path = RAW / wiki / "media.jsonl"
            if not path.exists():
                continue
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    title = str(item.get("title") or "").removeprefix("File:").replace("_", " ").casefold()
                    if title and item.get("url"):
                        self.media[(wiki, title)] = item["url"]
        for wiki in WIKIS:
            path = RAW / wiki / "templates.jsonl"
            if not path.exists():
                continue
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    template = json.loads(line)
                    defaults = template_defaults(template.get("wikitext") or "")
                    if defaults:
                        self.defaults[(wiki, template_name(template.get("title", "")))] = defaults

    def build_pages(self) -> None:
        self.allocate_pages()
        self.allocate_release_groups()
        self.index_entities()
        for (wiki, pageid), page in self.pages.items():
            self.emit_webpage(wiki, page)
            if page.get("redirect"):
                self.emit_redirect(wiki, page)
                continue
            nodes = self.nodes[(wiki, pageid)]
            kind = self.kinds[(wiki, pageid)]
            self.emit_page(wiki, page, kind, nodes)
            parsed = templates_of(page.get("wikitext") or "")
            params: dict[str, list[str]] = {}
            secondary: list[dict[str, list[str]]] = []
            seen_kind = False
            for name, values in parsed:
                if kind_of(name) is None and name != "lyrics":
                    continue
                if kind_of(name) is not None:
                    if seen_kind:
                        secondary.append(values)
                        continue
                    seen_kind = True
                supplied = False
                for key, items in values.items():
                    params.setdefault(key, []).extend(items)
                    supplied = True
                if not supplied:
                    for key, items in self.defaults.get((wiki, name), {}).items():
                        params.setdefault(key, []).extend(items)
            if kind == "song":
                seen_titles = {
                    fold_name(plain(self.secondary_text(values, "title", "name")))
                    for values in secondary
                    if plain(self.secondary_text(values, "title", "name"))
                }
                for name, values in templates_of(page.get("wikitext") or "", recursive=True):
                    if kind_of(name) != "song":
                        continue
                    title = plain(self.secondary_text(values, "title", "name"))
                    if not title or titles_equivalent(title, page["title"]) or fold_name(title) in seen_titles:
                        continue
                    secondary.append(values)
                    seen_titles.add(fold_name(title))
            for key, items in expanded_fields(page.get("expanded_infobox")).items():
                if not any(not blank(item) for item in params.get(key, [])):
                    params.setdefault(key, []).extend(items)
            self.page_text = page.get("wikitext") or ""
            self.current_page = (wiki, page["pageid"])
            self.emit_fields(wiki, page, nodes, params)
            self.emit_intro_names(page, nodes)
            expanded = page.get("expanded_infobox")
            expanded_nodes = expanded if isinstance(expanded, list) else ([expanded] if expanded else [])
            self.emit_secondary(wiki, page, kind, nodes, params, secondary, expanded_nodes[1:])
            self.page_text = ""
            self.current_page = None
            self.emit_lyrics(wiki, page, nodes)
            self.emit_links(wiki, page, nodes)
            self.emit_listing(wiki, page, nodes)
        self.apply_combined_durations()
        self.emit_album_track_credits()

    def album_infobox_params(self, page: dict) -> dict[str, list[str]]:
        params: dict[str, list[str]] = {}
        seen_kind = False
        for name, values in templates_of(page.get("wikitext") or ""):
            if kind_of(name) is None:
                continue
            if seen_kind:
                continue
            seen_kind = True
            for key, items in values.items():
                params.setdefault(key, []).extend(items)
        for key, items in expanded_fields(page.get("expanded_infobox")).items():
            if not any(not blank(item) for item in params.get(key, [])):
                params.setdefault(key, []).extend(items)
        return params

    def composition_for_track(self, wiki: str, title: str, link: str | None) -> str | None:
        candidates: list[str] = []
        if link:
            candidates.append(link)
        candidates.append(title)
        versioned = bool(VERSION_MARK_RE.search(title or "") or (link and VERSION_MARK_RE.search(link)))
        if not versioned:
            lookup = base_title(title)
            unmarked = TRAILING_VERSION_RE.sub("", title).strip() or title
            candidates.extend([lookup, unmarked])
            if link:
                candidates.append(base_title(link))
        for candidate in candidates:
            if not candidate:
                continue
            work = self.existing_title(wiki, candidate, "work")
            if work:
                return work
        return None

    def album_track_compositions(self, wiki: str, page: dict) -> list[tuple[int, str, str]]:
        found: list[tuple[int, str, str]] = []
        for position, (title, link) in enumerate(primary_listing_tracks(page.get("wikitext") or ""), start=1):
            work = self.composition_for_track(wiki, title, link)
            if work:
                found.append((position, title, work))
        return found

    def credit_targets(self, scope: dict[str, object], tracks: list[tuple[int, str, str]]) -> list[str]:
        if not tracks:
            return []
        if scope.get("all"):
            return list(dict.fromkeys(work for _position, _title, work in tracks))
        numbers = scope.get("tracks")
        if isinstance(numbers, list) and numbers:
            by_position = {position: work for position, _title, work in tracks}
            chosen = [by_position[number] for number in numbers if number in by_position]
            if len(chosen) != len(numbers):
                return []
            return list(dict.fromkeys(chosen))
        title = scope.get("title")
        if isinstance(title, str) and title:
            matched = [
                work
                for _position, track_title, work in tracks
                if titles_equivalent(title, track_title)
                or fold_name(title) == fold_name(track_title)
                or fold_name(title) == fold_name(base_title(track_title))
            ]
            unique = list(dict.fromkeys(matched))
            return unique if len(unique) == 1 else []
        works = list(dict.fromkeys(work for _position, _title, work in tracks))
        return works if len(works) == 1 else []

    def emit_album_track_credits(self) -> None:
        for (wiki, pageid), page in self.pages.items():
            if page.get("redirect"):
                continue
            nodes = self.nodes.get((wiki, pageid), {})
            if not nodes.get("album") or nodes.get("work"):
                continue
            params = self.album_infobox_params(page)
            tracks = self.album_track_compositions(wiki, page)
            if not tracks:
                continue
            self.page_text = page.get("wikitext") or ""
            self.current_page = (wiki, pageid)
            for key, predicate in (
                ("lyric", SCHEMA + "lyricist"),
                ("lyrics", SCHEMA + "lyricist"),
                ("arranger", CP + "arranger"),
                ("arrange", CP + "arranger"),
            ):
                for value in params.get(key, []):
                    if blank(value):
                        continue
                    if not re.search(r"\{\{|\[\[", value) and len(plain(value)) > 280:
                        continue
                    for line in chunks(value):
                        names, scope = credit_scope(line)
                        if not names or blank(names):
                            continue
                        targets = self.credit_targets(scope, tracks)
                        if not targets:
                            continue
                        for iri in self.referents(wiki, names, "artist", SCHEMA + "Person", commas=True):
                            for work in targets:
                                self.add(work, predicate, iri)
            self.page_text = ""
            self.current_page = None

    def allocate_pages(self) -> None:
        for (wiki, pageid), page in self.pages.items():
            if page.get("redirect"):
                continue
            names = [name for name, _ in templates_of(page.get("wikitext") or "")]
            kind = page_kind(names) or "page"
            identifier = published_identifier_kind(names, kind)
            self.kinds[(wiki, pageid)] = kind
            self.identifier_kinds[(wiki, pageid)] = identifier
            self.nodes[(wiki, pageid)] = self.make_nodes(wiki, pageid, kind, identifier)

    def allocate_release_groups(self) -> None:
        for match in self.matches:
            if match.get("status") != "matched" or match.get("entity_type") != "song":
                continue
            if match.get("mb_type") != "release-group":
                continue
            key = (match["wiki"], match["pageid"])
            nodes = self.nodes.get(key)
            page = self.pages.get(key)
            if not nodes or not page:
                continue
            album = local("album", match["wiki"], match["pageid"])
            nodes["album"] = album
            if album not in self.albums:
                self.typ(album, SCHEMA + "MusicAlbum")
                self.derive(album, page["url"])
                self.source_label(album, match.get("title") or page["title"], page_language(page))
                self.albums.add(album)

    def make_nodes(self, wiki: str, pageid: int, kind: str, identifier: str | None = None) -> dict[str, str]:
        primary = local(identifier or kind, wiki, pageid)
        nodes = {"primary": primary, kind: primary}
        self.typ(primary, KIND_TYPE[kind])
        if kind == "song":
            recording = local("recording", wiki, pageid)
            nodes.update(work=primary, recording=recording)
            self.works.add(primary)
            self.recordings.add(recording)
            self.typ(recording, SCHEMA + "MusicRecording")
        if kind == "album":
            self.albums.add(primary)
        return nodes

    def version_recording(self, wiki: str, page: dict, nodes: dict[str, str], note: str | None) -> str:
        key = version_key(note)
        recording = nodes.get("recording")
        if not key or not recording or not nodes.get("work"):
            return recording or ""
        slot = (wiki, page["pageid"], key)
        if slot not in self.version_recordings:
            iri = local("recording-version", wiki, page["pageid"], key)
            self.version_recordings[slot] = iri
            self.typ(iri, SCHEMA + "MusicRecording")
            self.derive(iri, page["url"])
            self.source_label(iri, page["title"], page_language(page))
            self.add(iri, SCHEMA + "disambiguatingDescription", literal(plain(note or key)))
            self.add(iri, SCHEMA + "recordingOf", nodes["work"])
            self.recordings.add(iri)
            self.recording_work[iri] = nodes["work"]
            for subject, predicate, obj in list(self.graph.triples):
                if subject == recording and predicate == SCHEMA + "inAlbum":
                    self.add(iri, SCHEMA + "inAlbum", obj)
        return self.version_recordings[slot]

    def emit_signature(self, wiki: str, person: str, value: str) -> None:
        urls = re.findall(r'src="(https?://[^"]+)"', value or "")
        if urls:
            for url in urls:
                self.add(person, CP + "signature", literal(url))
            return
        name = plain(value).replace("File:", "").strip()
        if not name or blank(name):
            return
        found = self.media.get((wiki, name.replace("_", " ").casefold()))
        if not found:
            found = resolve_wiki_file(self.wiki_base(wiki) + "api.php", name, self.image_cache)
        self.add(person, CP + "signature", literal(found or name))

    def ensure_release(self, wiki: str, page: dict, nodes: dict[str, str]) -> str:
        if nodes.get("release"):
            return nodes["release"]
        release = local("release", wiki, page["pageid"])
        nodes["release"] = release
        self.typ(release, SCHEMA + "MusicRelease")
        self.typ(release, MO + "Release")
        self.derive(release, page["url"])
        self.source_label(release, page["title"], page_language(page))
        return release

    def emit_webpage(self, wiki: str, page: dict) -> None:
        page_iri = page["url"]
        self.typ(page_iri, SCHEMA + "WebPage")
        self.source_label(page_iri, page["title"], page_language(page))
        self.add(page_iri, SCHEMA + "inLanguage", literal(page.get("pagelanguage") or "en"))
        self.typ(page_iri, PROV + "Entity")
        description = page_description(page)
        if description:
            self.add(page_iri, SCHEMA + "description", literal(description))

    def wiki_page_url(self, wiki: str, title: str) -> str:
        sample = next(page["url"] for (name, _), page in self.pages.items() if name == wiki)
        root = sample.split("/wiki/", 1)[0]
        return root + "/wiki/" + quote(title.replace(" ", "_"), safe=":_()'!-.")

    def emit_redirect(self, wiki: str, page: dict) -> None:
        target_title = (page.get("redirect_target") or "").replace("_", " ").strip()
        target = self.page_by_title(wiki, target_title)
        if target and target.get("pageid") != page.get("pageid"):
            self.add(page["url"], SCHEMA + "relatedLink", target["url"])
            nodes = self.nodes.get((wiki, target["pageid"]))
            if nodes:
                self.add(page["url"], SCHEMA + "mainEntity", nodes["primary"])
                self.add_name(nodes["primary"], SCHEMA + "alternateName", page["title"])
                return
        if target_title:
            self.add(page["url"], SCHEMA + "relatedLink", self.wiki_page_url(wiki, target_title))

    def emit_page(self, wiki: str, page: dict, kind: str, nodes: dict[str, str]) -> None:
        page_iri = page["url"]
        self.add(page_iri, SCHEMA + "mainEntity", nodes["primary"])
        for iri in dict.fromkeys(nodes.values()):
            self.source_label(iri, page["title"], page_language(page))
            self.derive(iri, page_iri)
        if kind == "song":
            self.add(nodes["recording"], SCHEMA + "recordingOf", nodes["work"])
            self.recording_work[nodes["recording"]] = nodes["work"]
        description = page_description(page)
        if description:
            self.add(nodes["primary"], SCHEMA + "description", literal(description))

    def emit_intro_names(self, page: dict, nodes: dict[str, str]) -> None:
        lead, names = intro_names(page.get("wikitext") or "")
        if not names or not lead_matches(lead, page["title"]):
            return
        holder = nodes["primary"]
        for name, lang in names:
            self.add(holder, SCHEMA + "alternateName", literal(name, lang))
            if covers_title(page["title"], lang):
                self.offer_label(holder, name, lang, 3)

    def emit_fields(self, wiki: str, page: dict, nodes: dict[str, str], params: dict[str, list[str]]) -> None:
        source = page["url"]
        work = nodes.get("work")
        recording = nodes.get("recording")
        album = nodes.get("album")
        release = nodes.get("release")
        template_names = [name for name, _values in templates_of(page.get("wikitext") or "")]
        single = any(name in SINGLE_TEMPLATES for name in template_names)
        publication = any(
            params.get(key)
            for key in (
                "label", "labels", "format", "format(s)", "distributor", "distributors", "distributed_by",
                "length", "running time", "runtime", "running_time", "released", "release_date",
            )
        )
        carrier = any(params.get(key) for key in ("format", "format(s)", "distributor", "distributors", "distributed_by"))
        if publication and (kind_is_album(nodes) or single or carrier) and (work or album):
            release = self.ensure_release(wiki, page, nodes)
            if kind_is_album(nodes) and release:
                self.add(album, SCHEMA + "albumRelease", release)
                self.linked_releases.add(release)
        person = nodes.get("person") or nodes.get("group")
        holder = nodes["primary"]
        def values(key: str) -> list[str]:
            return [item for item in params.get(key, []) if not blank(item)]

        def text(key: str) -> str:
            return values(key)[0] if values(key) else ""

        def link_for(key: str) -> str:
            for candidate in (f"{key} link", f"{key}_link", f"{key}link", key.replace(" ", "") + "link"):
                value = text(candidate)
                if value:
                    return value
            return ""

        name_keys = (
            "name", "title", "title1", "original title", "alternate title", "other names",
            "nickname(s)", "korean", "stage name", "name full en", "name full ko",
            "name hangul", "title hangul", "hangul", "name thai", "japanese",
            "thai", "name english", "name katakana", "name hanja", "hanja", "hiragana", "katakana", "kanji",
        )
        source_lang = page_language(page)
        infobox = next((name for name in template_names if kind_of(name) is not None), "")
        for key in name_keys:
            hint = FIELD_LANG.get(key)
            for value in values(key):
                for name, lang, name_kind in marked_names(value):
                    tagged = lang or hint
                    predicate = SCHEMA + "name" if key in {"name", "title", "title1"} and not name_kind else SCHEMA + "alternateName"
                    if person and name_kind == "legal":
                        self.add_name(person, CP + "personalLegalName", name, tagged)
                    elif person and name_kind == "birth":
                        self.add_name(person, CP + "birthName", name, tagged)
                    elif predicate == SCHEMA + "name" and not tagged:
                        full_name = key == "name" and (wiki, infobox) in FULL_NAME_TEMPLATES
                        if full_name and display_text(name) != page["title"]:
                            self.add_name(holder, predicate, name)
                        else:
                            for part, part_lang in source_literals(name, source_lang):
                                self.add(holder, predicate, literal(part, part_lang))
                    else:
                        self.add_name(holder, predicate, name, tagged)
                        if name_kind or predicate != SCHEMA + "alternateName":
                            continue
                        display = key in DISPLAY_NAME_FIELDS or (key in SCRIPT_NAME_FIELDS and not nodes.get("person"))
                        if display and tagged:
                            for part, part_lang in name_literals(name, tagged):
                                if script_matches(part, part_lang):
                                    self.offer_label(holder, part, part_lang, 2)
                        elif key == "original title":
                            for part, part_lang in name_literals(name):
                                if part_lang != "und" and covers_title(page["title"], part_lang):
                                    self.offer_label(holder, part, part_lang, 4)
        for key in ("birth name", "birth_name"):
            for value in values(key):
                for name, lang, _ in marked_names(value):
                    self.add_name(holder, CP + "birthName", name, lang)
        for key in ("birth date", "birthdate", "born"):
            parsed = find_date(text(key))
            if person and parsed and nodes.get("person"):
                self.add(person, SCHEMA + "birthDate", literal(parsed[0], datatype=parsed[1]))
            elif nodes.get("animal") and parsed:
                self.add(nodes["animal"], CP + "animalBirthDate", literal(parsed[0], datatype=parsed[1]))
            if key == "born" and person and text(key):
                remainder = plain(text(key))
                if parsed:
                    remainder = remainder.replace(parsed[0], " ")
                remainder = re.sub(r"\s+", " ", remainder).strip(" ,")
                if remainder and not blank(remainder) and not date_only(remainder):
                    self.add(person, SCHEMA + "birthPlace", self.ensure_named(wiki, remainder, SCHEMA + "Place"))
        died = one_date(text("died"))
        if person and died:
            self.add(person, SCHEMA + "deathDate", literal(died[0], datatype=died[1]))
        for key, predicate in (("birth place", SCHEMA + "birthPlace"), ("birthplace", SCHEMA + "birthPlace"), ("birth_place", SCHEMA + "birthPlace"), ("place_of_death", SCHEMA + "deathPlace")):
            if text(key) and person:
                place = self.ensure_named(wiki, plain(text(key)), SCHEMA + "Place")
                self.add(person, predicate, place)
        if text("origin") and (nodes.get("person") or nodes.get("group")):
            place = self.ensure_named(wiki, plain(text("origin")), SCHEMA + "Place")
            self.typ(holder, MO + "MusicArtist")
            self.add(holder, MO + "origin", place)
        founded = one_date(text("founded"))
        if nodes.get("org") and founded:
            self.add(nodes["org"], SCHEMA + "foundingDate", literal(founded[0], datatype=founded[1]))
        for key in ("start_date", "start date", "start", "end_date", "end date", "end"):
            parsed = one_date(text(key))
            if not parsed or not (nodes.get("tour") or nodes.get("event") or nodes.get("series")):
                continue
            predicate = SCHEMA + "startDate" if key.startswith("start") else SCHEMA + "endDate"
            self.add(holder, predicate, literal(parsed[0], datatype=parsed[1]))
        for key in ("location", "locations", "venue", "headquarters"):
            if text(key):
                self.add(holder, SCHEMA + "location", self.ensure_named(wiki, plain(text(key)), SCHEMA + "Place"))
        if recording and text("studio"):
            for piece in chunks(text("studio")):
                name = re.sub(r"\s*\[\d+\]", "", plain(piece)).strip(" .")
                if name and not blank(name):
                    self.add(recording, SCHEMA + "locationCreated", self.ensure_named(wiki, name, SCHEMA + "Place"))
        for key in ("country", "country_of_origin", "country of origin"):
            raw = text(key)
            if raw and (nodes.get("movie") or nodes.get("series")):
                for piece in chunks(raw):
                    name = plain(piece)
                    if not name:
                        continue
                    if "," in name:
                        self.add(holder, SCHEMA + "location", self.ensure_named(wiki, name, SCHEMA + "Place"))
                    else:
                        self.add(holder, SCHEMA + "countryOfOrigin", self.ensure_named(wiki, name, SCHEMA + "Country"))
        if holder not in {nodes.get("person"), nodes.get("group"), nodes.get("animal"), nodes.get("org")}:
            for key in ("language", "languages", "original language(s)", "original_language"):
                for value in values(key):
                    originals, subtitles = language_values(value)
                    for name in originals:
                        self.add(holder, SCHEMA + "inLanguage", literal(name))
                    subtitle_predicate = SCHEMA + "subtitleLanguage" if nodes.get("movie") else CP + "subtitleLanguage"
                    for name in subtitles:
                        self.add(holder, subtitle_predicate, literal(name))
        for key in ("location(s)", "locations"):
            if nodes.get("series") and text(key):
                for piece in chunks(text(key)):
                    name = plain(piece)
                    if name:
                        self.add(holder, SCHEMA + "locationCreated", self.ensure_named(wiki, name, SCHEMA + "Place"))
        for key in ("original network", "network", "airing"):
            if nodes.get("series"):
                for value in values(key):
                    for iri in self.referents(wiki, value, "org", SCHEMA + "Organization", commas=True):
                        self.add(holder, SCHEMA + "publisher", iri)
        for key in ("created by", "created_by"):
            if nodes.get("series"):
                for value in values(key):
                    fallback = SCHEMA + "Organization" if re.search(r"entertainment|studio|production|records", value, re.I) else SCHEMA + "Person"
                    for iri in self.referents(wiki, value, "artist", fallback, commas=True):
                        self.add(holder, SCHEMA + "creator", iri)
        if nodes.get("series"):
            for key in ("original release", "airdate", "release"):
                raw = re.sub(r"<ref\b[^>]*>.*?(?:</ref>|$)", " ", text(key), flags=re.I | re.S)
                bounds = date_bounds(raw)
                if bounds:
                    self.add(holder, SCHEMA + "startDate", literal(bounds[0][0], datatype=bounds[0][1]))
                    self.add(holder, SCHEMA + "endDate", literal(bounds[1][0], datatype=bounds[1][1]))
                    continue
                cleaned = plain(raw)
                if re.search(r"present|current", cleaned, re.I):
                    start = one_date(re.split(r"\s*[–—-]\s*", cleaned)[0])
                    if start:
                        self.add(holder, SCHEMA + "startDate", literal(start[0], datatype=start[1]))
                    self.add(holder, SCHEMA + "temporalCoverage", literal(cleaned))
                    continue
                single = one_date(raw)
                if single and key in {"airdate", "release"}:
                    event = local("publication", wiki, page["pageid"], holder.rsplit("/", 1)[-1])
                    self.typ(event, SCHEMA + "PublicationEvent")
                    self.derive(event, source)
                    self.add(event, SCHEMA + "startDate", literal(single[0], datatype=single[1]))
                    self.add(holder, SCHEMA + "publication", event)
        released = one_date(text("released") or text("release_date") or text("date") or text("original release"))
        if released:
            host = release or work or album or holder
            event = local("publication", wiki, page["pageid"], host.rsplit("/", 1)[-1])
            self.typ(event, SCHEMA + "PublicationEvent")
            self.derive(event, source)
            self.add(event, SCHEMA + "startDate", literal(released[0], datatype=released[1]))
            self.add(host, SCHEMA + "publication", event)
        recorded = text("recorded")
        if recording and recorded:
            parsed = one_date(recorded)
            if parsed:
                self.add(recording, SCHEMA + "dateCreated", literal(parsed[0], datatype=parsed[1]))
            elif span_text(recorded):
                self.add(recording, CP + "recordingPeriod", literal(span_text(recorded) or ""))
        for key in ("length", "running time", "runtime", "running_time"):
            target = recording or release or nodes.get("movie") or nodes.get("event") or nodes.get("series")
            if kind_is_album(nodes) and release:
                target = release
            for value in values(key):
                if recording and not kind_is_album(nodes):
                    parsed = versioned_durations(value)
                    song_lengths = {
                        duration_seconds(duration)
                        for duration, note in parsed
                        if not format_note(note) or "digital" in plain(note or "").casefold()
                    }
                    song_lengths.discard(None)
                    for duration, note in parsed:
                        if combined_note(note):
                            self.pending_combined.append((wiki, page, nodes, duration, note or ""))
                            continue
                        if format_note(note):
                            seconds = duration_seconds(duration)
                            if seconds is not None and song_lengths and seconds not in song_lengths:
                                host = release or self.ensure_release(wiki, page, nodes)
                                self.add(host, SCHEMA + "duration", literal(duration, datatype=XSD + "duration"))
                            else:
                                self.add(recording, SCHEMA + "duration", literal(duration, datatype=XSD + "duration"))
                            continue
                        host = self.version_recording(wiki, page, nodes, note) if version_key(note) else recording
                        self.add(host, SCHEMA + "duration", literal(duration, datatype=XSD + "duration"))
                else:
                    parsed_durations = durations(value)
                    if not parsed_durations:
                        clock = minute_duration(value)
                        if clock:
                            parsed_durations = [clock]
                    for duration in parsed_durations:
                        if target:
                            self.add(target, SCHEMA + "duration", literal(duration, datatype=XSD + "duration"))
        for key in ("genre", "genres"):
            for value in values(key):
                for piece in chunks(value, commas=True):
                    self.add(holder, SCHEMA + "genre", literal(plain(piece)))
        for key in ("label", "labels"):
            for value in values(key):
                for iri in self.referents(wiki, value, "org", SCHEMA + "Organization", commas=True):
                    if iri.rstrip("/").rsplit("/", 1)[-1] == "BMI":
                        if person:
                            self.add(person, CP + "associatedWith", iri)
                        continue
                    if person:
                        self.add(person, CP + "artistLabel", iri)
                    elif release:
                        self.add(release, SCHEMA + "recordLabel", iri)
        for key in ("artist", "mainartist1", "mainartist2", "mainartist3", "mainartist4", "main_artist", "performers", "artists"):
            for value in values(key):
                link = link_for(key)
                chosen = value if not link or external_target(link) else link
                iris = self.referents(wiki, chosen, "artist", SCHEMA + "Person", commas=True)
                for iri in iris:
                    if recording:
                        self.add(recording, SCHEMA + "byArtist", iri)
                    elif album:
                        self.add(album, SCHEMA + "byArtist", iri)
                    elif nodes.get("tour") or nodes.get("event"):
                        self.add(holder, SCHEMA + "performer", iri)
        for key in ("featured", "featured_artist"):
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    if not recording:
                        continue
                    role = local("role", "featured", wiki, page["pageid"], plain(value)[:40])
                    self.typ(role, SCHEMA + "Role")
                    self.add(role, SCHEMA + "roleName", literal("featured"))
                    self.add(role, SCHEMA + "byArtist", iri)
                    self.add(recording, SCHEMA + "byArtist", role)
        for key in ("member", "members", "member_of"):
            member_type = SCHEMA + "MusicGroup" if key == "member_of" else SCHEMA + "Person"
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", member_type, commas=True):
                    if nodes.get("group") and key != "member_of":
                        self.add(nodes["group"], SCHEMA + "member", iri)
                    elif person:
                        self.add(person, SCHEMA + "memberOf", iri)
        if text("position") and person:
            role = local("position", wiki, page["pageid"])
            self.typ(role, SCHEMA + "Role")
            self.derive(role, source)
            self.add(role, SCHEMA + "roleName", literal(plain(text("position"))))
            self.add(person, SCHEMA + "memberOf", role)
        for key in ("producer", "producers", "producer(s)", "produced_by", "executive_producers", "executive producer(s)"):
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    self.add(work or album or nodes.get("movie") or holder, SCHEMA + "producer", iri)
        for key in ("songwriter", "songwriters", "songwriter(s)", "writer"):
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    self.add(work or holder, SCHEMA + "creator", iri)
        for key in ("composer", "music", "music_by"):
            predicate = SCHEMA + "musicBy" if key == "music_by" else SCHEMA + "composer"
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    self.add(work or nodes.get("movie") or holder, predicate, iri)
        for key in ("lyric", "lyrics"):
            for value in values(key):
                if work and not re.search(r"\{\{|\[\[", value) and len(plain(value)) > 280:
                    continue
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    if work:
                        self.add(work, SCHEMA + "lyricist", iri)
        for key in ("album", "album 1", "album1", "album 2", "album2", "album_featured"):
            for value in values(key):
                link = link_for(key)
                if link and external_target(link):
                    iris = [self.ensure_named(wiki, plain(value), SCHEMA + "MusicAlbum")]
                else:
                    iris = self.referents(wiki, link or value, "album", SCHEMA + "MusicAlbum")
                for iri in iris:
                    if recording:
                        self.add(recording, SCHEMA + "inAlbum", iri)
                        for version in self.version_recordings.values():
                            if version.startswith(CP + "id/recording-version/" + quote(wiki, safe="") + "/" + quote(str(page["pageid"]), safe="") + "/"):
                                self.add(version, SCHEMA + "inAlbum", iri)
        for key in ("arranger", "arrange"):
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    if work:
                        self.add(work, CP + "arranger", iri)
        for key, predicate in (("a-side", CP + "aSide"), ("b-side", CP + "bSide")):
            for value in values(key):
                for iri in self.referents(wiki, value, "work", SCHEMA + "MusicComposition", commas=True):
                    if work:
                        self.add(work, predicate, iri)
        for number in range(1, 13):
            for key in (f"single-{number}", f"single_{number}"):
                for value in values(key):
                    link = text(key + "_link") or text(f"single_{number}_link")
                    for iri in self.referents(wiki, link or value, "work", SCHEMA + "MusicComposition"):
                        if album:
                            self.add(album, CP + "issuedSingle", iri)
                        released = one_date(text(key + "_released") or text(f"single_{number}_released"))
                        if released:
                            event = local("publication", wiki, page["pageid"], f"single-{number}")
                            self.typ(event, SCHEMA + "PublicationEvent")
                            self.derive(event, source)
                            self.add(event, SCHEMA + "startDate", literal(released[0], datatype=released[1]))
                            self.add(iri, SCHEMA + "publication", event)
        for key, predicate in (
            ("previous", CP + "previousItem"), ("previous1", CP + "previousItem"), ("previous2", CP + "previousItem"),
            ("next", CP + "nextItem"), ("next1", CP + "nextItem"), ("next2", CP + "nextItem"),
            ("prevt", CP + "previousItem"), ("nextt", CP + "nextItem"),
            ("prevtrack", CP + "previousItem"), ("prevtrack2", CP + "previousItem"),
            ("nexttrack", CP + "nextItem"), ("nexttrack2", CP + "nextItem"),
        ):
            for value in values(key):
                link = link_for(key)
                chosen = chronology_text(value if not link or external_target(link) else link)
                if not chosen or "selflink" in chosen.casefold() or plain(chosen).casefold() == page["title"].casefold():
                    continue
                if link and external_target(link):
                    name = plain(chronology_text(value))
                    if name:
                        self.add(holder, predicate, self.ensure_named(wiki, name, SCHEMA + "Thing"))
                    continue
                for iri in self.referents(wiki, chosen, "primary", SCHEMA + "Thing"):
                    if iri != holder:
                        self.add(holder, predicate, iri)
        for key in ("other",):
            for value in values(key):
                name = plain(value)
                if name and not blank(name):
                    self.add_name(holder, SCHEMA + "alternateName", name)
        for key in ("date_joined", "uploaded"):
            parsed = one_date(text(key))
            if parsed and nodes.get("channel"):
                self.add(nodes["channel"], SCHEMA + "dateCreated", literal(parsed[0], datatype=parsed[1]))
        for value in values("format") + values("format(s)"):
            mapped = FORMATS.get(plain(value).casefold())
            if mapped and release:
                self.add(release, SCHEMA + "musicReleaseFormat", mapped)
        kind_text = plain(text("type"))
        if album and kind_text.casefold() in PRODUCTION:
            self.add(album, SCHEMA + "albumProductionType", PRODUCTION[kind_text.casefold()])
        if album and kind_text.casefold() in RELEASE_KIND:
            self.add(album, SCHEMA + "albumReleaseType", RELEASE_KIND[kind_text.casefold()])
        if any(template_name(name) == "studio album" for name, _ in templates_of(page.get("wikitext") or "")) and album:
            self.add(album, SCHEMA + "albumProductionType", SCHEMA + "StudioAlbum")
        if any(template_name(name) == "live album" for name, _ in templates_of(page.get("wikitext") or "")) and album:
            self.add(album, SCHEMA + "albumProductionType", SCHEMA + "LiveAlbum")
        for key in ("director", "directed_by", "directed by"):
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    self.add(nodes.get("movie") or holder, SCHEMA + "director", iri)
        for key in ("starring",):
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    self.add(holder, SCHEMA + "actor", iri)
        for key in ("written_by", "written by"):
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    self.add(holder, SCHEMA + "author", iri)
        for value in values("edited_by"):
            for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                self.add(holder, SCHEMA + "editor", iri)
        for key in ("production_companies", "production_company", "company"):
            for value in values(key):
                for iri in self.referents(wiki, value, "org", SCHEMA + "Organization", commas=True):
                    self.add(holder, SCHEMA + "productionCompany", iri)
        for value in values("publisher"):
            for iri in self.referents(wiki, value, "org", SCHEMA + "Organization"):
                self.add(holder, SCHEMA + "publisher", iri)
        for key in ("distributor", "distributors", "distributed_by"):
            for value in values(key):
                for iri in self.referents(wiki, value, "org", SCHEMA + "Organization", commas=True):
                    self.add(release or holder, CP + "distributor", iri)
        for value in values("cinematography"):
            for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                if nodes.get("movie"):
                    self.add(nodes["movie"], CP + "cinematographer", iri)
        for value in values("opening theme"):
            for iri in self.referents(wiki, value, "work", SCHEMA + "MusicComposition"):
                self.add(holder, CP + "openingTheme", iri)
        for value in values("associated") + values("association"):
            for iri in self.referents(wiki, value, "primary", SCHEMA + "Thing", commas=True):
                self.add(holder, CP + "associatedWith", iri)
        for value in values("formerly_of") + values("former members"):
            for iri in self.referents(wiki, value, "artist", SCHEMA + "MusicGroup", commas=True):
                if nodes.get("group") and "former members" in params:
                    self.add(iri, CP + "formerMemberOf", nodes["group"])
                elif person:
                    self.add(person, CP + "formerMemberOf", iri)
        for value in values("agency"):
            for iri in self.referents(wiki, value, "org", SCHEMA + "Organization"):
                if person:
                    self.add(person, CP + "agency", iri)
        for value in values("partner"):
            for iri in self.referents(wiki, value, "artist", SCHEMA + "Person"):
                if person:
                    self.add(person, CP + "partner", iri)
        for value in values("spouse"):
            for iri in self.referents(wiki, value, "artist", SCHEMA + "Person"):
                if person:
                    self.add(person, SCHEMA + "spouse", iri)
        for key, predicate in (("parents", SCHEMA + "parent"), ("siblings", SCHEMA + "sibling")):
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    if person:
                        self.add(person, predicate, iri)
        if text("gender"):
            self.add(holder, SCHEMA + "gender", literal(plain(text("gender"))))
        if text("nationality") and person:
            self.add(person, SCHEMA + "nationality", self.ensure_named(wiki, plain(text("nationality")), SCHEMA + "Country"))
        for key, predicate in (("height", SCHEMA + "height"), ("weight", SCHEMA + "weight")):
            parsed_quantity = quantity(text(key))
            if parsed_quantity and person:
                measure = local(key, wiki, page["pageid"])
                self.typ(measure, SCHEMA + "QuantitativeValue")
                self.add(measure, SCHEMA + "value", literal(parsed_quantity[0], datatype=XSD + "decimal"))
                self.add(measure, SCHEMA + "unitText", literal(parsed_quantity[1]))
                self.add(person, predicate, measure)
        for key in ("occupation", "occupations", "job"):
            for value in values(key):
                for piece in chunks(value, commas=True):
                    if person:
                        self.add(person, SCHEMA + "jobTitle", literal(plain(piece)))
        for key in ("years_active", "years active", "active", "years"):
            if text(key):
                self.add(holder, CP + "yearsActive", literal(plain(text(key))))
        for key, predicate in (
            ("hair_color", CP + "hairColor"), ("eye_color", CP + "eyeColor"),
            ("eyes", CP + "eyeColor"), ("blood", CP + "bloodType"), ("zodiac", CP + "zodiacSign"),
        ):
            if text(key) and not blank(text(key)):
                self.add(holder, predicate, literal(plain(text(key))))
        for key in ("instrument", "instruments", "instrument(s)"):
            if text(key):
                self.add(holder, CP + "instrumentText", literal(plain(text(key))))
        if text("children") and person and re.fullmatch(r"\d+", plain(text("children"))):
            self.add(person, CP + "childCount", literal(plain(text("children")), datatype=XSD + "nonNegativeInteger"))
        if text("fandomname") and nodes.get("group"):
            self.add(nodes["group"], CP + "fandomName", literal(plain(text("fandomname"))))
        if nodes.get("animal"):
            if text("animal") and plain(text("animal")).casefold() not in {"unknown"}:
                self.add(nodes["animal"], CP + "speciesName", literal(plain(text("animal"))))
            if text("color"):
                self.add(nodes["animal"], CP + "animalColor", literal(plain(text("color"))))
            if text("breed") and plain(text("breed")).casefold() not in {"unknown", "mixed/unknown"}:
                self.add(nodes["animal"], CP + "breed", literal(plain(text("breed"))))
            if text("type"):
                self.add(nodes["animal"], CP + "speciesName", literal(plain(text("type"))))
            for value in values("owner(s)"):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    self.add(nodes["animal"], SCHEMA + "owner", iri)
        if nodes.get("character") and text("species"):
            self.add(nodes["character"], CP + "speciesName", literal(plain(text("species"))))
        if nodes.get("pairing"):
            for value in values("shipped"):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    self.add(nodes["pairing"], CP + "shippedPerson", iri)
            for value in values("rivals"):
                for iri in self.referents(wiki, value, "pairing", CP + "FanPairing", commas=True):
                    self.add(nodes["pairing"], CP + "rivalPairing", iri)
            if text("status"):
                self.add(nodes["pairing"], CP + "pairingStatus", literal(plain(text("status"))))
        if text("box_office"):
            self.add(holder, CP + "boxOffice", literal(plain(text("box_office"))))
        if text("attendance"):
            self.add(holder, CP + "reportedAttendance", literal(plain(text("attendance"))))
        for key, predicate in (("no._of_shows", CP + "showCount"), ("number_of_shows", CP + "showCount"), ("shows", CP + "showCount"), ("legs", CP + "legCount")):
            if text(key):
                self.add(holder, predicate, literal(plain(text(key))))
        if text("industry") and nodes.get("org"):
            self.add(nodes["org"], CP + "industry", literal(plain(text("industry"))))
        if text("frequency"):
            self.add(holder, CP + "publicationFrequency", literal(plain(text("frequency"))))
        if text("dresscode"):
            self.add(holder, CP + "dressCode", literal(plain(text("dresscode"))))
        if text("price"):
            self.add(holder, CP + "priceText", literal(plain(text("price"))))
        removed = one_date(text("removed_date"))
        if nodes.get("app") and removed:
            self.add(nodes["app"], CP + "removedDate", literal(removed[0], datatype=removed[1]))
        for key in ("platforms",):
            if text(key) and nodes.get("app"):
                self.add(nodes["app"], SCHEMA + "operatingSystem", literal(plain(text(key))))
        if text("versions") and nodes.get("app"):
            self.add(nodes["app"], SCHEMA + "softwareVersion", literal(plain(text("versions"))))
        if text("package_name") and nodes.get("app"):
            self.add(nodes["app"], SCHEMA + "identifier", literal(plain(text("package_name"))))
        if text("editor") and nodes.get("product"):
            for iri in self.referents(wiki, text("editor"), "org", SCHEMA + "Organization"):
                self.add(nodes["product"], SCHEMA + "manufacturer", iri)
        product_date = one_date(text("released")) if nodes.get("product") else None
        if product_date and nodes.get("product"):
            self.add(nodes["product"], SCHEMA + "releaseDate", literal(product_date[0], datatype=product_date[1]))
        for key in ("no. of episodes", "num episodes", "no._of_episodes"):
            count = leading_count(text(key))
            if count:
                self.add(holder, SCHEMA + "numberOfEpisodes", literal(count, datatype=XSD + "integer"))
        if text("no._of_seasons").isdigit():
            self.add(holder, SCHEMA + "numberOfSeasons", literal(plain(text("no._of_seasons")), datatype=XSD + "integer"))
        if text("handle"):
            self.add(holder, SCHEMA + "alternateName", literal(plain(text("handle"))))
        if text("number_of_videos").isdigit() and nodes.get("channel"):
            self.add(nodes["channel"], CP + "videoCount", literal(plain(text("number_of_videos")), datatype=XSD + "nonNegativeInteger"))
        for key in ("founder", "founder(s)"):
            for value in values(key):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    if nodes.get("org"):
                        self.add(nodes["org"], SCHEMA + "founder", iri)
        for value in values("parent"):
            for iri in self.referents(wiki, value, "org", SCHEMA + "Organization"):
                if nodes.get("org"):
                    self.add(nodes["org"], SCHEMA + "parentOrganization", iri)
        for value in values("subsidiary") + values("subsidiaries"):
            for iri in self.referents(wiki, value, "org", SCHEMA + "Organization", commas=True):
                if nodes.get("org"):
                    self.add(nodes["org"], SCHEMA + "subOrganization", iri)
        if text("legal") and nodes.get("org"):
            self.add(nodes["org"], SCHEMA + "legalName", literal(plain(text("legal"))))
        for key in ("website", "website_name", "website_link", "sns", "link", "links", "services"):
            for value in params.get(key, []):
                for target, _label in wikilinks(value):
                    if target.startswith("http"):
                        for address in extracted_urls(target):
                            self.add(holder, SCHEMA + "url", address)
                for address in extracted_urls(value):
                    self.add(holder, SCHEMA + "url", address)
        for value in values("awards"):
            self.add(holder, SCHEMA + "award", literal(plain(value)))
        if text("alma_master"):
            school = plain(text("alma_master"))
            if school and not re.search(r",", school) and re.search(r"college|university|school", school, re.I):
                self.add(holder, SCHEMA + "alumniOf", self.ensure_named(wiki, school, SCHEMA + "EducationalOrganization"))
        for value in values("songs_performed"):
            for iri in self.referents(wiki, value, "work", SCHEMA + "MusicComposition", commas=True):
                self.add(holder, SCHEMA + "workPerformed", iri)
        if nodes.get("tour") or nodes.get("event"):
            for key in ("associated_album", "album"):
                for value in values(key):
                    for iri in self.referents(wiki, value, "album", SCHEMA + "MusicAlbum"):
                        self.add(holder, SCHEMA + "about", iri)
            for value in values("project"):
                for iri in self.project_referents(wiki, value):
                    self.add(holder, SCHEMA + "about", iri)
            for value in values("event"):
                for iri in self.referents(wiki, value, "event", SCHEMA + "Event"):
                    self.add(holder, SCHEMA + "about", iri)
        for value in values("guests") + values("acts"):
            role_name = "guest" if value in values("guests") else "opening act"
            for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                role = local("role", role_name, wiki, page["pageid"], plain(value)[:40])
                self.typ(role, SCHEMA + "Role")
                self.add(role, SCHEMA + "roleName", literal(role_name))
                self.add(role, SCHEMA + "performer", iri)
                self.add(holder, SCHEMA + "performer", role)
        for value in values("host"):
            for iri in self.referents(wiki, value, "org", SCHEMA + "Organization"):
                self.add(holder, SCHEMA + "organizer", iri)
        if nodes.get("person"):
            for value in values("signature"):
                self.emit_signature(wiki, nodes["person"], value)
        self.emit_images(wiki, page, nodes)

    def secondary_text(self, params: dict[str, list[str]], *keys: str) -> str:
        for key in keys:
            for item in params.get(key, []):
                if not blank(item):
                    return item
        return ""

    def emit_secondary(
        self,
        wiki: str,
        page: dict,
        kind: str,
        nodes: dict[str, str],
        params: dict[str, list[str]],
        secondary: list[dict[str, list[str]]],
        expanded_secondary: list[object] | None = None,
    ) -> None:
        merged: list[dict[str, list[str]]] = []
        for index, values in enumerate(secondary):
            item = {key: list(items) for key, items in values.items()}
            if expanded_secondary and index < len(expanded_secondary):
                for key, extras in expanded_fields([expanded_secondary[index]]).items():
                    if not any(not blank(entry) for entry in item.get(key, [])):
                        item[key] = list(extras)
                    elif key in {"release_date", "released", "date", "previous", "previous1", "next", "next1"}:
                        item[key] = list(extras)
            merged.append(item)
        if kind == "product":
            self.emit_product_versions(wiki, page, nodes, params, merged)
            return
        if kind != "song":
            return
        remixes: list[tuple[str, dict[str, list[str]]]] = []
        for values in merged:
            title = plain(self.secondary_text(values, "title", "name"))
            if not title or titles_equivalent(title, page["title"]):
                continue
            if not re.search(r"\bremix\b", title, re.I):
                continue
            remixes.append((title, values))
        for title, values in remixes:
            self.emit_remix(wiki, page, nodes, title, values, remix_slot(title, len(remixes)))

    def emit_remix(
        self,
        wiki: str,
        page: dict,
        nodes: dict[str, str],
        title: str,
        params: dict[str, list[str]],
        slot: str = "remix",
    ) -> None:
        source = page["url"]
        work = self.ensure_named(wiki, title, SCHEMA + "Thing")
        self.typ(work, SCHEMA + "MusicComposition")
        recording = local("recording-version", wiki, page["pageid"], slot)
        self.typ(recording, SCHEMA + "MusicRecording")
        self.derive(recording, source)
        self.source_label(recording, title, page_language(page))
        self.add(recording, SCHEMA + "recordingOf", work)
        self.recordings.add(recording)
        self.recording_work[recording] = work
        if nodes.get("work"):
            self.add(work, SCHEMA + "isBasedOn", nodes["work"])
        artist = nodes.get("person") or nodes.get("group")
        if artist:
            self.add(recording, SCHEMA + "byArtist", artist)
        for key in ("featured", "featured_artist"):
            for value in params.get(key, []):
                if blank(value):
                    continue
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    role = local("role", "featured", wiki, page["pageid"], plain(value)[:40])
                    self.typ(role, SCHEMA + "Role")
                    self.add(role, SCHEMA + "roleName", literal("featured"))
                    self.add(role, SCHEMA + "byArtist", iri)
                    self.add(recording, SCHEMA + "byArtist", role)
        for key in ("songwriter", "songwriters", "songwriter(s)", "writer"):
            for value in params.get(key, []):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    self.add(work, SCHEMA + "creator", iri)
        for key in ("producer", "producers", "producer(s)", "produced_by"):
            for value in params.get(key, []):
                for iri in self.referents(wiki, value, "artist", SCHEMA + "Person", commas=True):
                    self.add(work, SCHEMA + "producer", iri)
        released = one_date(plain(self.secondary_text(params, "released", "release_date")))
        if released:
            event = local("publication", wiki, page["pageid"], slot)
            self.typ(event, SCHEMA + "PublicationEvent")
            self.derive(event, source)
            self.add(event, SCHEMA + "startDate", literal(released[0], datatype=released[1]))
            self.add(recording, SCHEMA + "publication", event)
        length = self.secondary_text(params, "length")
        for duration in durations(length) if length else []:
            self.add(recording, SCHEMA + "duration", literal(duration, datatype=XSD + "duration"))
        if length and not durations(length):
            clock = minute_duration(length)
            if clock:
                self.add(recording, SCHEMA + "duration", literal(clock, datatype=XSD + "duration"))
        for key, predicate in (
            ("previous", CP + "previousItem"), ("previous1", CP + "previousItem"),
            ("next", CP + "nextItem"), ("next1", CP + "nextItem"),
        ):
            for value in params.get(key, []):
                chosen = chronology_text(value)
                if not chosen or "selflink" in chosen.casefold() or plain(chosen).casefold() == title.casefold():
                    continue
                for iri in self.referents(wiki, chosen, "primary", SCHEMA + "Thing"):
                    if iri != work:
                        self.add(work, predicate, iri)

    def product_version_dates(self, value: str) -> list[tuple[str, tuple[str, str]]]:
        found: list[tuple[str, tuple[str, str]]] = []
        for piece in chunks(value):
            marker = re.search(r"\(\s*(version\s*\d+)\s*\)", plain(piece), re.I)
            parsed = one_date(piece)
            if marker and parsed:
                found.append((re.sub(r"\s+", " ", marker.group(1)).strip(), parsed))
        return found

    def emit_product_versions(
        self,
        wiki: str,
        page: dict,
        nodes: dict[str, str],
        params: dict[str, list[str]],
        secondary: list[dict[str, list[str]]],
    ) -> None:
        product = nodes.get("product")
        if not product:
            return
        source = page["url"]
        versions: dict[str, str] = {}
        date_value = self.secondary_text(params, "date")
        for index, (label, parsed) in enumerate(self.product_version_dates(date_value), start=1):
            iri = local("product", wiki, page["pageid"], index)
            versions[label.casefold()] = iri
            self.typ(iri, SCHEMA + "Product")
            self.derive(iri, source)
            self.source_label(iri, label, page_language(page))
            self.add(iri, SCHEMA + "releaseDate", literal(parsed[0], datatype=parsed[1]))
            self.add(iri, SCHEMA + "isVariantOf", product)
        for values in secondary:
            name = plain(self.secondary_text(values, "name", "title"))
            if not name or titles_equivalent(name, page["title"]):
                continue
            key = "version 1" if name.casefold() in {"v1", "version 1"} else name.casefold()
            iri = versions.get(key)
            if not iri:
                iri = local("product", wiki, page["pageid"], name)
                self.typ(iri, SCHEMA + "Product")
                self.derive(iri, source)
                self.add(iri, SCHEMA + "isVariantOf", product)
            self.add_name(iri, SCHEMA + "alternateName", name)
            released = one_date(plain(self.secondary_text(values, "released", "release_date")))
            if released:
                event = local("publication", wiki, page["pageid"], page["pageid"])
                self.typ(event, SCHEMA + "PublicationEvent")
                self.derive(event, source)
                self.add(event, SCHEMA + "startDate", literal(released[0], datatype=released[1]))
                self.add(iri, SCHEMA + "publication", event)
            editor = self.secondary_text(values, "editor")
            if editor:
                for org in self.referents(wiki, editor, "org", SCHEMA + "Organization"):
                    self.add(iri, SCHEMA + "manufacturer", org)

    def emit_images(self, wiki: str, page: dict, nodes: dict[str, str]) -> None:
        found: list[tuple[str, str, str]] = []

        def walk(node: object) -> None:
            if isinstance(node, dict):
                if node.get("url") and node.get("source"):
                    image = self.representative_image(str(node["url"]))
                    if image:
                        found.append((str(node["source"]).casefold(), image, str(node.get("caption") or "")))
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(page.get("expanded_infobox"))
        if not found:
            page_image = verified_pageimage(page)
            if page_image:
                found.append(("pageimage", page_image, ""))
        for _source_name, url, caption in found:
            self.add(nodes["primary"], SCHEMA + "image", url)
            if caption and not blank(caption):
                image = local("image", page["pageid"], url[-24:])
                self.typ(image, SCHEMA + "ImageObject")
                self.add(image, SCHEMA + "contentUrl", url)
                self.add(image, SCHEMA + "caption", literal(plain(caption)))
                self.add(nodes["primary"], SCHEMA + "image", image)
        if nodes.get("person"):
            def signatures(node: object) -> None:
                if isinstance(node, dict):
                    data = node.get("data")
                    if node.get("type") == "data" and isinstance(data, dict) and str(data.get("source") or "").casefold() == "signature":
                        self.emit_signature(wiki, nodes["person"], str(data.get("value") or ""))
                    for value in node.values():
                        signatures(value)
                elif isinstance(node, list):
                    for value in node:
                        signatures(value)

            signatures(page.get("expanded_infobox"))

    def emit_lyrics(self, wiki: str, page: dict, nodes: dict[str, str]) -> None:
        work = nodes.get("work")
        if not work:
            return
        wordings: dict[str, str] = {}
        for name, params in templates_of(page.get("wikitext") or ""):
            if name != "lyrics":
                continue
            for key, lang in LYRIC_LANG.items():
                raw = "".join(params.get(key, []))
                text = wording_of(raw)
                if not text:
                    continue
                iri = local("lyrics", wiki, page["pageid"], key)
                wordings[key] = iri
                self.typ(iri, CP + "LyricsText")
                self.derive(iri, page["url"])
                self.add(iri, SCHEMA + "text", literal(text))
                self.add(iri, SCHEMA + "inLanguage", literal(lang))
                self.add(work, SCHEMA + "lyrics", iri)
            roman = wording_of("".join(params.get("rom", [])))
            if roman:
                iri = local("lyrics", wiki, page["pageid"], "rom")
                self.typ(iri, CP + "LyricsText")
                self.derive(iri, page["url"])
                self.add(iri, SCHEMA + "text", literal(roman))
                source_wording = wordings.get("han") or wordings.get("kor") or work
                self.add(iri, CP + "romanizationOf", source_wording)
                self.add(work, SCHEMA + "lyrics", iri)
            for key in ("performance", "coachella"):
                text = wording_of("".join(params.get(key, [])))
                if not text:
                    continue
                iri = local("lyrics", wiki, page["pageid"], key)
                self.typ(iri, CP + "LyricsText")
                self.derive(iri, page["url"])
                self.add(iri, SCHEMA + "text", literal(text))
                self.add(work, CP + "performanceLyrics", iri)
            korean = wordings.get("han") or wordings.get("kor")
            if korean:
                for key in ("eng", "spa", "ind"):
                    if key in wordings:
                        self.add(korean, SCHEMA + "workTranslation", wordings[key])
            self.emit_sung_lines(wiki, page, wordings.get("han"))

    def emit_sung_lines(self, wiki: str, page: dict, lyrics_iri: str | None) -> None:
        if not lyrics_iri:
            return
        parsed = mwparserfromhell.parse(re.sub(r"</?poem[^>]*>", "", page.get("wikitext") or "", flags=re.I))
        index = 0
        for template in parsed.filter_templates():
            if template_name(template.name) != "color lyrics" or not template.has("1") or not template.has("2"):
                continue
            singer = plain(str(template.get("1").value))
            text = plain(str(template.get("2").value))
            if not text:
                continue
            index += 1
            line = local("line", wiki, page["pageid"], index)
            self.typ(line, CP + "LyricsText")
            self.derive(line, page["url"])
            self.add(line, SCHEMA + "text", literal(text))
            self.add(lyrics_iri, SCHEMA + "hasPart", line)
            if singer.casefold() == "all":
                continue
            person = self.existing_title(wiki, singer, "artist") or self.ensure_named(wiki, singer, SCHEMA + "Person")
            self.add(line, CP + "sungBy", person)

    def emit_links(self, wiki: str, page: dict, nodes: dict[str, str]) -> None:
        source = nodes["primary"]
        for link in page.get("links") or []:
            if link.get("ns") not in {0, 114}:
                continue
            target = self.page_by_title(wiki, link.get("title") or "")
            if not target or target.get("pageid") == page.get("pageid"):
                continue
            self.add(page["url"], SCHEMA + "relatedLink", target["url"])
            target_nodes = self.nodes.get((wiki, target["pageid"]))
            if target_nodes and target_nodes["primary"] != source:
                self.add(source, CP + "relatedEntity", target_nodes["primary"])
        for link in page.get("langlinks") or []:
            url = link.get("url")
            title = (link.get("title") or "").strip()
            lang = link.get("lang") or ""
            if not url or not title or not lang:
                continue
            self.add(page["url"], SCHEMA + "relatedLink", url)
            stub = local("lang", wiki, page["pageid"], lang)
            self.typ(stub, SCHEMA + "Thing")
            self.derive(stub, page["url"])
            self.label(stub, title, lang if language_tag(lang) else None)
            self.add(stub, SCHEMA + "inLanguage", literal(lang))
            self.add(source, CP + "languageCounterpart", stub)
            translated = counterpart_name(page.get("title") or "", title)
            tagged = language_tag(lang)
            if translated and tagged:
                self.add_name(source, SCHEMA + "name", translated, tagged)
                for part, part_lang in name_literals(translated, tagged):
                    self.offer_label(source, part, part_lang, 1)
        for item in page.get("extlinks") or []:
            url = item if isinstance(item, str) else item.get("url") if isinstance(item, dict) else ""
            if isinstance(url, str) and url.startswith("http"):
                self.add(page["url"], SCHEMA + "relatedLink", url)
        for item in page.get("iwlinks") or []:
            url = item.get("url") if isinstance(item, dict) else item
            if isinstance(url, str) and url.startswith("http"):
                self.add(page["url"], SCHEMA + "relatedLink", url)

    def add_tracklist(
        self,
        wiki: str,
        page: dict,
        hosts: list[str],
        tracks: list[tuple],
        name: str,
        index: int,
        nodes: dict[str, str] | None = None,
    ) -> None:
        if not hosts or not tracks:
            return
        listing = local("tracklist", wiki, page["pageid"], index)
        self.typ(listing, SCHEMA + "ItemList")
        self.derive(listing, page["url"])
        self.add(listing, SCHEMA + "itemListOrder", SCHEMA + "ItemListOrderAscending")
        if name:
            self.source_label(listing, name, page_language(page))
        for host in hosts:
            self.add(host, SCHEMA + "track", listing)
        for position, track in enumerate(tracks, start=1):
            title, seconds = track[0], track[1]
            item = local("track", wiki, page["pageid"], index, position)
            note = track[2] if len(track) > 2 else None
            lookup = base_title(title)
            unmarked = TRAILING_VERSION_RE.sub("", title).strip() or title
            link = (
                self.track_link_target(page, title)
                or self.track_link_target(page, lookup)
                or self.track_link_target(page, unmarked)
            )
            titles = [lookup, title, unmarked]
            distinct_version = bool(link and version_mismatch(title, link)) or version_mismatch(title, unmarked)
            if link:
                titles.extend([link, base_title(link)])
            work = None
            recording = self.existing_title(wiki, title, "recording") or self.existing_title(wiki, lookup, "recording")
            for candidate in titles:
                work = work or self.existing_title(wiki, candidate, "work")
                if not recording and not distinct_version:
                    recording = recording or self.existing_title(wiki, candidate, "recording")
                if work and (recording or distinct_version):
                    break
            if nodes and recording and recording == nodes.get("recording") and version_key(note):
                recording = self.version_recording(wiki, page, nodes, note)
            if not work:
                work = self.ensure_named(wiki, lookup, SCHEMA + "MusicComposition")
                self.works.add(work)
            fresh = recording is None
            if fresh:
                recording = local("listed-recording", wiki, page["pageid"], index, position)
                self.typ(recording, SCHEMA + "MusicRecording")
                self.derive(recording, page["url"])
                self.source_label(recording, title, page_language(page))
                self.recordings.add(recording)
                self.add(recording, SCHEMA + "recordingOf", work)
            if seconds is not None and (fresh or not self.page_states_length(recording)):
                duration = duration_ms(seconds * 1000)
                if duration:
                    self.add(recording, SCHEMA + "duration", literal(duration, datatype=XSD + "duration"))
            self.typ(item, SCHEMA + "ListItem")
            self.add(item, SCHEMA + "position", literal(str(position), datatype=XSD + "integer"))
            self.add(item, SCHEMA + "item", recording)
            self.add(listing, SCHEMA + "itemListElement", item)

    def release_group(self, wiki: str, page: dict, nodes: dict[str, str]) -> str:
        if nodes.get("album"):
            return nodes["album"]
        group = local("album", wiki, page["pageid"])
        if group not in self.albums:
            self.typ(group, SCHEMA + "MusicAlbum")
            self.derive(group, page["url"])
            self.source_label(group, page["title"], page_language(page))
            self.albums.add(group)
        return group

    def apply_combined_durations(self) -> None:
        for wiki, page, nodes, duration, note in self.pending_combined:
            keys = []
            text = plain(note).casefold()
            if "red" in text:
                keys.append("red")
            if "green" in text:
                keys.append("green")
            if "blue" in text:
                keys.append("blue")
            applied = False
            for key in keys:
                iri = self.version_recordings.get((wiki, page["pageid"], key))
                if iri:
                    self.add(iri, SCHEMA + "duration", literal(duration, datatype=XSD + "duration"))
                    applied = True
            if not applied and nodes.get("recording"):
                self.add(nodes["recording"], SCHEMA + "duration", literal(duration, datatype=XSD + "duration"))
        self.pending_combined = []

    def emit_listing(self, wiki: str, page: dict, nodes: dict[str, str]) -> None:
        wikitext = page.get("wikitext") or ""
        if nodes.get("album"):
            hosts = [nodes["album"]]
            if nodes.get("release"):
                hosts.append(nodes["release"])
            sections = listing_sections(wikitext) or [("", listed_tracks(wikitext))]
            for index, (name, tracks) in enumerate(sections):
                self.add_tracklist(wiki, page, hosts, tracks, name, index, nodes)
            return
        if not nodes.get("release"):
            return
        editions = edition_lists(wikitext)
        if editions:
            group = self.release_group(wiki, page, nodes)
            for index, (name, tracks) in enumerate(editions, start=1):
                edition = local("release", wiki, page["pageid"], index)
                self.typ(edition, SCHEMA + "MusicRelease")
                self.typ(edition, MO + "Release")
                self.derive(edition, page["url"])
                self.source_label(edition, name, page_language(page))
                self.add(group, SCHEMA + "albumRelease", edition)
                self.linked_releases.add(edition)
                self.add_tracklist(wiki, page, [edition], tracks, name, index, nodes)
            return
        sections = listing_sections(wikitext) or [("", listed_tracks(wikitext))]
        for index, (name, tracks) in enumerate(sections):
            self.add_tracklist(wiki, page, [nodes["release"]], tracks, name, index, nodes)

    def emit_matches(self) -> None:
        for match in self.matches:
            if match.get("status") != "matched" or not match.get("mbid"):
                continue
            key = (match["wiki"], match["pageid"])
            nodes = self.nodes.get(key)
            if not nodes:
                continue
            if match["entity_type"] == "artist":
                self.add(nodes["primary"], OWL_SAME, mb("artist", match["mbid"]))
            elif match["entity_type"] == "album":
                self.add(nodes["primary"], OWL_SAME, mb("release-group", match["mbid"]))
            elif match["entity_type"] == "song" and match.get("mb_type") == "recording":
                recording = nodes.get("recording")
                if recording:
                    matched = mb("recording", match["mbid"])
                    self.add(recording, OWL_SAME, matched)
                    self.matched_recordings.add(match["mbid"])
                    self.recording_work[matched] = nodes["work"]
                    source = f"https://musicbrainz.org/ws/2/recording/{match['mbid']}"
                    self.typ(source, PROV + "Entity")
                    self.typ(matched, SCHEMA + "MusicRecording")
                    self.derive(matched, source)
                    if match.get("mb_name"):
                        self.label(matched, match["mb_name"])
            elif match["entity_type"] == "song" and match.get("mb_type") == "release-group":
                album = local("album", match["wiki"], match["pageid"])
                if album not in self.albums:
                    self.typ(album, SCHEMA + "MusicAlbum")
                    self.derive(album, self.pages[key]["url"])
                    self.source_label(album, match.get("title") or "", page_language(self.pages[key]))
                    self.albums.add(album)
                self.add(album, OWL_SAME, mb("release-group", match["mbid"]))

    def emit_display_labels(self) -> None:
        artists = {artist["id"]: artist for artist in self.artists}
        personal: dict[str, set[str]] = {}
        for subject, predicate, obj in self.graph.triples:
            if predicate in {CP + "birthName", CP + "personalLegalName"} and obj.startswith('"'):
                personal.setdefault(subject, set()).add(fold_name(lexical(obj)[0]))
        for match in self.matches:
            if match.get("status") != "matched" or match.get("entity_type") != "artist":
                continue
            key = (match["wiki"], match["pageid"])
            nodes = self.nodes.get(key)
            artist = artists.get(match.get("mbid"))
            if not nodes or not artist:
                continue
            holder = nodes["primary"]
            source_lang = page_language(self.pages.get(key)) or ""
            excluded = set(personal.get(holder, set()))
            excluded |= {
                fold_name(alias.get("name") or "")
                for alias in artist.get("aliases") or []
                if (alias.get("type") or "").casefold() == "legal name"
            }
            verified = self.primary_aliases.get(artist["id"], set())
            candidates: dict[str, list[tuple[str, str]]] = {}
            for alias in artist.get("aliases") or []:
                tag = language_tag(alias.get("locale"))
                name = (alias.get("name") or "").strip()
                if (alias.get("type") or "").casefold() != "artist name" or not tag or not name:
                    continue
                if (alias.get("name"), alias.get("locale"), alias.get("type")) not in verified:
                    continue
                if tag.split("-")[0].casefold() == source_lang.split("-")[0].casefold():
                    continue
                if fold_name(name) in excluded or not script_matches(name, tag):
                    continue
                candidates.setdefault(tag.casefold(), []).append((name, tag))
            used = False
            slots = self.display_labels.setdefault(holder, {})
            wiki_languages = {slot.split("-")[0] for slot in slots}
            for locale, found in candidates.items():
                found = list(dict.fromkeys(found))
                if locale.split("-")[0] in wiki_languages or len(found) != 1:
                    continue
                name, tag = found[0]
                slots[locale] = (5, literal(name, tag))
                used = True
            if used:
                self.add(holder, PROV + "wasDerivedFrom", f"https://musicbrainz.org/ws/2/artist/{artist['id']}")
        for subject, slots in self.display_labels.items():
            identified = [slot for slot, (rank, _obj) in slots.items() if slot != "und" and rank == 0]
            for slot, (_rank, obj) in slots.items():
                if slot == "und" and identified:
                    continue
                self.add(subject, RDFS_LABEL, obj)

    def stub_related_artist(self, artist: dict) -> None:
        identifier = artist.get("id")
        if not identifier or identifier in self.dumped_artists:
            return
        iri = mb("artist", identifier)
        source = f"https://musicbrainz.org/ws/2/artist/{identifier}"
        self.typ(source, PROV + "Entity")
        self.typ(iri, mb_artist_class(artist.get("type")))
        self.derive(iri, source)
        if artist.get("name"):
            self.label(iri, artist["name"])
        if artist.get("sort-name"):
            self.add(iri, CP + "sortName", literal(artist["sort-name"]))
        if artist.get("disambiguation"):
            self.add(iri, SCHEMA + "disambiguatingDescription", literal(artist["disambiguation"]))

    def emit_musicbrainz(self) -> None:
        self.dumped_artists = {artist["id"] for artist in self.artists}
        for artist in self.artists:
            iri = mb("artist", artist["id"])
            source = f"https://musicbrainz.org/ws/2/artist/{artist['id']}"
            self.typ(source, PROV + "Entity")
            self.typ(iri, mb_artist_class(artist.get("type")))
            self.derive(iri, source)
            self.label(iri, artist.get("name") or "")
            if artist.get("sort-name"):
                self.add(iri, CP + "sortName", literal(artist["sort-name"]))
            if artist.get("disambiguation"):
                self.add(iri, SCHEMA + "disambiguatingDescription", literal(artist["disambiguation"]))
            if artist.get("area"):
                area = artist["area"]["name"] if isinstance(artist["area"], dict) else str(artist["area"])
                if area:
                    self.typ(iri, MO + "MusicArtist")
                    self.add(iri, MO + "origin", self.ensure_named("musicbrainz", area, SCHEMA + "Place"))
            life = artist.get("life-span") or {}
            begin = one_date(life.get("begin") or "")
            end = one_date(life.get("end") or "") if life.get("end") else None
            if artist.get("type") == "Person":
                if begin:
                    self.add(iri, SCHEMA + "birthDate", literal(begin[0], datatype=begin[1]))
                if end:
                    self.add(iri, SCHEMA + "deathDate", literal(end[0], datatype=end[1]))
            elif artist.get("type") == "Group":
                if begin:
                    self.add(iri, SCHEMA + "foundingDate", literal(begin[0], datatype=begin[1]))
                if end:
                    self.add(iri, SCHEMA + "dissolutionDate", literal(end[0], datatype=end[1]))
            for alias in artist.get("aliases") or []:
                alias_type = (alias.get("type") or "").casefold()
                if alias_type == "search hint" or not alias.get("name"):
                    continue
                if alias.get("type") is None and not alias.get("locale"):
                    continue
                tagged = language_tag(alias.get("locale")) or script_lang(alias["name"]) or "und"
                if alias_type == "legal name" and artist.get("type") == "Person":
                    self.add_name(iri, CP + "personalLegalName", alias["name"], tagged)
                else:
                    self.add_name(iri, SCHEMA + "alternateName", alias["name"], tagged)
            for tag in artist.get("tags") or []:
                if tag.get("name"):
                    self.add(iri, SCHEMA + "keywords", literal(tag["name"]))
            self.emit_artist_relations(iri, artist)
        for group in self.groups:
            iri = mb("release-group", group["id"])
            source = f"https://musicbrainz.org/ws/2/release-group/{group['id']}"
            self.typ(source, PROV + "Entity")
            self.typ(iri, SCHEMA + "MusicAlbum")
            self.derive(iri, source)
            self.label(iri, group.get("title") or "")
            if group.get("disambiguation"):
                self.add(iri, SCHEMA + "disambiguatingDescription", literal(group["disambiguation"]))
            primary = RELEASE_KIND.get((group.get("primary-type") or "").casefold())
            if primary:
                self.add(iri, SCHEMA + "albumReleaseType", primary)
            for secondary in group.get("secondary-types") or []:
                production = PRODUCTION.get(secondary.casefold())
                if production:
                    self.add(iri, SCHEMA + "albumProductionType", production)
            first = one_date(group.get("first-release-date") or "")
            if first:
                self.add(iri, SCHEMA + "datePublished", literal(first[0], datatype=first[1]))
            for credit in group.get("artist-credit") or []:
                credited = credit.get("artist") or {}
                artist = credited.get("id")
                if artist:
                    self.stub_related_artist(credited)
                    self.add(iri, SCHEMA + "byArtist", mb("artist", artist))
            text = credit_text(group.get("artist-credit") or [])
            if text:
                self.add(iri, SCHEMA + "creditText", literal(text))
            for tag in group.get("tags") or []:
                if tag.get("name"):
                    self.add(iri, SCHEMA + "keywords", literal(tag["name"]))
        for release in self.releases:
            self.emit_release(release)

    def emit_artist_relations(self, iri: str, artist: dict) -> None:
        for relation in artist.get("relations") or []:
            if relation.get("target-type") == "url":
                url = ((relation.get("url") or {}).get("resource"))
                if not url:
                    continue
                predicate = SCHEMA + "sameAs" if relation.get("type", "").casefold() in SAME_URLS else SCHEMA + "url"
                if relation.get("type") == "image":
                    image = self.representative_image(url)
                    if image:
                        self.add(iri, SCHEMA + "image", image)
                    continue
                self.add(iri, predicate, url)
                continue
            other_artist = relation.get("artist") or {}
            other = other_artist.get("id")
            if not other:
                continue
            self.stub_related_artist(other_artist)
            target = mb("artist", other)
            forward = relation.get("direction") != "backward"
            source, dest = (iri, target) if forward else (target, iri)
            kind = relation.get("type")
            begin = one_date(relation.get("begin") or "")
            end = one_date(relation.get("end") or "") if relation.get("end") else None
            if kind == "member of band":
                person = iri if forward else target
                group = target if forward else iri
                if begin or end:
                    person_id = person.rsplit("/", 1)[-1]
                    group_id = group.rsplit("/", 1)[-1]
                    role = local("mb-role", person_id, group_id, relation.get("begin") or "open")
                    self.typ(role, SCHEMA + "OrganizationRole")
                    self.add(group, SCHEMA + "member", role)
                    self.add(role, SCHEMA + "member", person)
                    if begin:
                        self.add(role, SCHEMA + "startDate", literal(begin[0], datatype=begin[1]))
                    if end:
                        self.add(role, SCHEMA + "endDate", literal(end[0], datatype=end[1]))
                else:
                    self.add(person, SCHEMA + "memberOf", group)
            elif kind == "parent":
                self.add(dest, SCHEMA + "parent", source)
            elif kind == "sibling":
                self.add(iri, SCHEMA + "sibling", target)
            elif kind == "married":
                self.add(iri, SCHEMA + "spouse", target)
            elif kind == "founder":
                self.add(dest, SCHEMA + "founder", source)
            elif kind == "is person":
                self.add(iri, OWL_SAME, target)
            elif kind == "artist rename":
                other_name = (relation.get("artist") or {}).get("name")
                if other_name:
                    self.add(iri, SCHEMA + "alternateName", literal(other_name))
            elif kind == "collaboration":
                self.add(source, CP + "collaboration", dest)
            elif kind == "tribute":
                self.add(source, CP + "tributeTo", dest)
            elif kind in {"supporting musician", "vocal supporting musician", "instrumental supporting musician"}:
                self.add(source, CP + "supportingPerformer", dest)
            elif kind == "involved with":
                self.add(source, CP + "partner", dest)

    def emit_release(self, release: dict) -> None:
        iri = mb("release", release["id"])
        source = f"https://musicbrainz.org/ws/2/release/{release['id']}"
        self.typ(source, PROV + "Entity")
        self.typ(iri, SCHEMA + "MusicRelease")
        self.typ(iri, MO + "Release")
        self.derive(iri, source)
        self.label(iri, release.get("title") or "")
        if release.get("disambiguation"):
            self.add(iri, SCHEMA + "disambiguatingDescription", literal(release["disambiguation"]))
        group = (release.get("release-group") or {}).get("id")
        if group:
            self.add(mb("release-group", group), SCHEMA + "albumRelease", iri)
        status = STATUS.get((release.get("status") or "").casefold())
        if status:
            self.add(iri, MO + "release_status", status)
        if release.get("barcode"):
            self.add(iri, MO + "gtin", literal(str(release["barcode"])))
        place = None
        if release.get("country"):
            code = release["country"]
            place = local("country", code)
            special = {"XE": "Europe", "XW": "[Worldwide]"}
            if code in special:
                self.typ(place, SCHEMA + "Place")
                self.add(place, SCHEMA + "name", literal(special[code]))
            else:
                self.typ(place, SCHEMA + "Country")
            self.add(place, SCHEMA + "identifier", literal(code))
            self.add(iri, MO + "publishing_location", place)
        parsed = one_date(release.get("date") or "")
        if parsed or place:
            event = local("mb-publication", release["id"])
            self.typ(event, SCHEMA + "PublicationEvent")
            self.derive(event, source)
            if parsed:
                self.add(event, SCHEMA + "startDate", literal(parsed[0], datatype=parsed[1]))
            if place:
                self.add(event, SCHEMA + "location", place)
            self.add(iri, SCHEMA + "publication", event)
        for credit in release.get("artist-credit") or []:
            credited = credit.get("artist") or {}
            artist = credited.get("id")
            if artist:
                self.stub_related_artist(credited)
                self.add(iri, SCHEMA + "byArtist", mb("artist", artist))
        text = credit_text(release.get("artist-credit") or [])
        if text:
            self.add(iri, SCHEMA + "creditText", literal(text))
        for medium in release.get("media") or []:
            disc = local("mb-disc", release["id"], medium.get("position") or 1)
            self.typ(disc, SCHEMA + "ItemList")
            self.derive(disc, source)
            self.add(iri, SCHEMA + "track", disc)
            self.add(disc, SCHEMA + "itemListOrder", SCHEMA + "ItemListOrderAscending")
            disc_position = medium.get("position")
            if str(disc_position).isdigit():
                self.add(disc, SCHEMA + "position", literal(str(disc_position), datatype=XSD + "integer"))
            mapped = FORMATS.get((medium.get("format") or "").casefold())
            if mapped:
                self.add(iri, SCHEMA + "musicReleaseFormat", mapped)
            for track in medium.get("tracks") or []:
                recording_id = ((track.get("recording") or {}).get("id"))
                if not recording_id:
                    continue
                recording = mb("recording", recording_id)
                self.emit_mb_recording(track, recording, source)
                item = local("mb-item", release["id"], medium.get("position") or 1, track.get("position") or track.get("number") or 0)
                self.typ(item, SCHEMA + "ListItem")
                position = track.get("number") or track.get("position")
                if str(position).isdigit():
                    self.add(item, SCHEMA + "position", literal(str(position), datatype=XSD + "integer"))
                elif position not in (None, ""):
                    self.add(item, SCHEMA + "position", literal(str(position)))
                self.add(item, SCHEMA + "item", recording)
                self.add(disc, SCHEMA + "itemListElement", item)

    def emit_mb_recording(self, track: dict, recording: str, source: str) -> None:
        info = track.get("recording") or {}
        self.typ(recording, SCHEMA + "MusicRecording")
        self.derive(recording, source)
        self.label(recording, info.get("title") or track.get("title") or "")
        if info.get("disambiguation"):
            self.add(recording, SCHEMA + "disambiguatingDescription", literal(info["disambiguation"]))
        duration = duration_ms(info.get("length") if info.get("length") is not None else track.get("length"))
        if duration:
            self.add(recording, SCHEMA + "duration", literal(duration, datatype=XSD + "duration"))
        self.recordings.add(recording)
        if recording not in self.recording_work and info.get("id") not in self.matched_recordings:
            work = local("mb-work", info.get("id") or recording)
            self.typ(work, SCHEMA + "MusicComposition")
            self.derive(work, source)
            self.label(work, info.get("title") or track.get("title") or "")
            self.works.add(work)
            self.recording_work[recording] = work
            self.add(recording, SCHEMA + "recordingOf", work)
        elif info.get("id") in self.matched_recordings:
            work = self.recording_work.get(recording)
            if work:
                self.add(recording, SCHEMA + "recordingOf", work)


def release_page(iri: str) -> tuple[str, str]:
    parts = iri.rstrip("/").split("/")
    if len(parts) >= 2 and parts[-1].isdigit() and parts[-2].isdigit():
        return parts[-3], parts[-2]
    return parts[-2], parts[-1]


def kind_is_album(nodes: dict[str, str]) -> bool:
    return "album" in nodes and nodes.get("primary") == nodes.get("album")


def mb(kind: str, identifier: str) -> str:
    slug = {"release-group": "release-group", "artist": "artist", "release": "release", "recording": "recording"}[kind]
    return f"https://musicbrainz.org/{slug}/{identifier}"


def check(builder: Builder) -> dict[str, int]:
    triples = builder.graph.triples
    lyrics_objects = {obj for _, pred, obj in triples if pred == SCHEMA + "lyrics"}
    literal_lyrics = [obj for obj in lyrics_objects if obj.startswith('"')]
    untyped = []
    types: dict[str, set[str]] = {}
    for subject, pred, obj in triples:
        if pred == RDF_TYPE:
            types.setdefault(subject, set()).add(obj)
    for obj in lyrics_objects:
        if CP + "LyricsText" not in types.get(obj, set()):
            untyped.append(obj)
    collapsed = []
    for subject, pred, obj in triples:
        if pred == OWL_SAME and subject in builder.works and (obj in builder.recordings or "/recording/" in obj):
            collapsed.append((subject, obj))
        if pred == OWL_SAME and subject in builder.works and "/release-group/" in obj:
            collapsed.append((subject, obj))
    same_as = sum(1 for _, pred, obj in triples if pred == OWL_SAME and "musicbrainz.org" in obj)
    durations = {(subj, obj) for subj, pred, obj in triples if pred == SCHEMA + "duration"}
    conflicts = 0
    for subject, pred, obj in triples:
        if pred != OWL_SAME or "/recording/" not in obj:
            continue
        left = {value for (iri, value) in durations if iri == subject}
        right = {value for (iri, value) in durations if iri == obj}
        if left and right and left != right:
            conflicts += 1
    dbpedia = [pred for _, pred, obj in triples if "dbpedia.org/ontology" in pred or "dbpedia.org/ontology" in obj]
    report = {
        "triples": len(triples),
        "literal_lyrics": len(literal_lyrics),
        "untyped_lyrics": len(untyped),
        "collapsed_works": len(collapsed),
        "musicbrainz_sameas": same_as,
        "duration_conflicts_kept": conflicts,
        "dbpedia_terms": len(dbpedia),
        "related_entities": sum(1 for _, pred, _ in triples if pred == CP + "relatedEntity"),
        "related_links": sum(1 for _, pred, _ in triples if pred == SCHEMA + "relatedLink"),
    }
    problems = []
    if report["literal_lyrics"] or report["untyped_lyrics"]:
        problems.append("lyrics are not wordings")
    if report["collapsed_works"]:
        problems.append("a composition was identified with a recording or release group")
    if report["dbpedia_terms"]:
        problems.append("DBpedia terms were emitted")
    if report["related_entities"] == 0 or report["related_links"] == 0:
        problems.append("page links and entity links were not both emitted")
    matched = [match for match in builder.matches if match.get("status") == "matched" and match.get("mbid")]
    if len(matched) != 408:
        problems.append(f"match file no longer has 408 matches ({len(matched)})")
    linked = {obj for _, pred, obj in triples if pred == OWL_SAME}
    missing_matches = 0
    for match in matched:
        if match["entity_type"] == "artist":
            iri = mb("artist", match["mbid"])
        elif match["entity_type"] == "album" or match.get("mb_type") == "release-group":
            iri = mb("release-group", match["mbid"])
        else:
            iri = mb("recording", match["mbid"])
        if iri not in linked:
            missing_matches += 1
    report["matched_sameas"] = len(matched) - missing_matches
    if missing_matches:
        problems.append(f"{missing_matches} matched entities have no owl:sameAs")
    page_urls = {page.get("url") for page in builder.pages.values()}
    web_pages = {subject for subject, pred, obj in triples if pred == RDF_TYPE and obj == SCHEMA + "WebPage"}
    report["wiki_pages"] = len(page_urls & web_pages)
    report["wiki_pages_extracted"] = len(page_urls)
    if page_urls - web_pages:
        problems.append(f"{len(page_urls - web_pages)} extracted pages are missing from the graph")
    report["animals"] = sum(1 for subject, kinds in types.items() if CP + "Animal" in kinds and "/animal/" in subject)
    report["pairings"] = sum(1 for subject, kinds in types.items() if CP + "FanPairing" in kinds and "/pairing/" in subject)
    if report["animals"] == 0 or report["pairings"] == 0:
        problems.append("animals or fan pairings have no instances")
    junk_people = []
    for subject, pred, obj in triples:
        if pred != SCHEMA + "name" or "/name/" not in subject or "/Person/" not in subject or not obj.startswith('"'):
            continue
        value, _lang = lexical(obj)
        cleaned = person_name(value)
        if cleaned is None or cleaned != value:
            junk_people.append(value)
    report["junk_people"] = len(junk_people)
    if junk_people:
        problems.append(f"{len(junk_people)} person names are dates or credit fragments")
    release_objects = {obj for _, pred, obj in triples if pred == SCHEMA + "albumRelease"}
    missing_release_links = [iri for iri in builder.linked_releases if iri not in release_objects]
    report["local_releases_linked"] = len(builder.linked_releases) - len(missing_release_links)
    if missing_release_links:
        problems.append(f"{len(missing_release_links)} local releases are not linked to an album")
    report["schema_track"] = sum(1 for _, pred, _ in triples if pred == SCHEMA + "track")
    if report["schema_track"] == 0:
        problems.append("ordered tracklists are not using schema:track")
    mb_releases = {
        subject for subject, pred, obj in triples
        if pred == RDF_TYPE and obj == SCHEMA + "MusicRelease" and subject.startswith("https://musicbrainz.org/release/")
    }
    report["musicbrainz_releases"] = len(mb_releases)
    if len(mb_releases) != 64:
        problems.append(f"MusicBrainz releases are {len(mb_releases)}, not 64")
    mb_tracks = sum(1 for subject, pred, obj in triples if pred == RDF_TYPE and obj == SCHEMA + "ListItem" and "/mb-item/" in subject)
    report["musicbrainz_tracks"] = mb_tracks
    if mb_tracks != 696:
        problems.append(f"MusicBrainz track occurrences are {mb_tracks}, not 696")
    untagged_hangul = 0
    tagged_names = 0
    for _, pred, obj in triples:
        if pred not in {SCHEMA + "name", SCHEMA + "alternateName"} or not obj.startswith('"'):
            continue
        value, lang = lexical(obj)
        if lang:
            tagged_names += 1
        elif re.search(r"[\uac00-\ud7af]", value):
            untagged_hangul += 1
    report["tagged_names"] = tagged_names
    report["untagged_hangul_names"] = untagged_hangul
    if untagged_hangul:
        problems.append(f"{untagged_hangul} Hangul names have no language tag")
    cross_page = 0
    for subject, pred, obj in triples:
        if pred != SCHEMA + "albumRelease" or "/id/album/" not in subject or "/id/release/" not in obj:
            continue
        if release_page(subject) != release_page(obj):
            cross_page += 1
    report["cross_page_album_releases"] = cross_page
    if cross_page:
        problems.append(f"{cross_page} song releases are typed as editions of another album")
    mistyped_labels = 0
    for subject, pred, _obj in triples:
        if pred == SCHEMA + "recordLabel" and SCHEMA + "MusicRelease" not in types.get(subject, set()):
            mistyped_labels += 1
    report["record_label_outside_release"] = mistyped_labels
    if mistyped_labels:
        problems.append(f"{mistyped_labels} recordLabel statements are not on a music release")
    unresolved_redirects = 0
    for (wiki, _pageid), page in builder.pages.items():
        if not page.get("redirect"):
            continue
        target = builder.page_by_title(wiki, page.get("redirect_target") or "")
        if not target or target.get("redirect"):
            continue
        nodes = builder.nodes.get((wiki, target["pageid"]))
        if not nodes or (page["url"], SCHEMA + "mainEntity", nodes["primary"]) not in triples:
            unresolved_redirects += 1
    report["unresolved_redirects"] = unresolved_redirects
    if unresolved_redirects:
        problems.append(f"{unresolved_redirects} redirects do not resolve to their target entity")
    maroon = [
        subject for subject, pred, obj in triples
        if pred == SCHEMA + "name" and lexical(obj)[0] == "Maroon 5"
    ]
    if not maroon or any(SCHEMA + "MusicGroup" not in types.get(subject, set()) for subject in maroon):
        problems.append("Maroon 5 is not typed as a music group")
    if any(SCHEMA + "Person" in types.get(subject, set()) for subject in maroon):
        problems.append("Maroon 5 is typed as a person")
    song = builder.nodes.get(("shaniapedia", 288), {})
    album_page = builder.nodes.get(("shaniapedia", 207), {})
    recording = song.get("recording")
    album_iri = album_page.get("album")
    in_album = [obj for subj, pred, obj in triples if subj == recording and pred == SCHEMA + "inAlbum"]
    if album_iri not in in_album or any("/name/" in obj for obj in in_album):
        problems.append("Up! does not point at the existing album")
    song_durations = {obj for subj, pred, obj in triples if subj == recording and pred == SCHEMA + "duration"}
    if '"PT2M53S"^^xsd:duration' in song_durations and '"PT3M13S"^^xsd:duration' in song_durations:
        problems.append("Up! version durations are on the same recording")
    red = CP + "id/recording-version/shaniapedia/288/red"
    green = CP + "id/recording-version/shaniapedia/288/green"
    blue = CP + "id/recording-version/shaniapedia/288/blue"
    if CP + "id/recording-version/shaniapedia/288/red-green" in types:
        problems.append("Up! combined version label created a recording")
    for version in (red, green):
        if '"PT2M53S"^^xsd:duration' not in {obj for subj, pred, obj in triples if subj == version and pred == SCHEMA + "duration"}:
            problems.append("Up! red and green duration 2:53 was not kept")
    if '"PT3M13S"^^xsd:duration' not in {obj for subj, pred, obj in triples if subj == blue and pred == SCHEMA + "duration"}:
        problems.append("Up! blue duration 3:13 was not kept")
    release = song.get("release")
    if any(subj == release and pred == SCHEMA + "track" for subj, pred, _obj in triples):
        problems.append("Up! edition tracklists are still on one release")
    edition_releases = {
        subject for subject, pred, obj in triples
        if pred == RDF_TYPE and obj == SCHEMA + "MusicRelease" and subject.startswith(CP + "id/release/shaniapedia/288/")
    }
    if len(edition_releases) != 8:
        problems.append(f"Up! edition releases are {len(edition_releases)}, not 8")
    for listing in [obj for subj, pred, obj in triples if subj in edition_releases and pred == SCHEMA + "track"]:
        count = sum(1 for subj, pred, _obj in triples if subj == listing and pred == SCHEMA + "itemListElement")
        if count >= 19:
            problems.append("Up! single has the album tracklist")
    album_lists = [obj for subj, pred, obj in triples if subj == album_iri and pred == SCHEMA + "track"]
    album_count = max(
        (sum(1 for subj, pred, _obj in triples if subj == listing and pred == SCHEMA + "itemListElement") for listing in album_lists),
        default=0,
    )
    if album_count != 19:
        problems.append(f"Up! album tracklist has {album_count} tracks")
    for wiki, pageid, label in (("shaniapedia", None, "Shania Twain"), ("aya_nakamura", None, "Aya Nakamura")):
        pages = [page for (found_wiki, _pageid), page in builder.pages.items() if found_wiki == wiki and page.get("title") == label]
        if not pages:
            problems.append(f"{label} page is missing")
            continue
        nodes = builder.nodes.get((wiki, pages[0]["pageid"]), {})
        labels = [obj for subj, pred, obj in triples if subj == nodes.get("primary") and pred == CP + "artistLabel"]
        if not labels:
            problems.append(f"{label} record labels were dropped")
    rec_people = [
        subject for subject, pred, obj in triples
        if pred == SCHEMA + "name" and lexical(obj)[0] == "Rec. 118" and SCHEMA + "Person" in types.get(subject, set())
    ]
    if rec_people:
        problems.append("Rec. 118 is typed as a person")
    self_derived = sum(
        1 for subj, pred, obj in triples
        if pred == PROV + "wasDerivedFrom" and subj == obj and subj in page_urls
    )
    report["self_derived_pages"] = self_derived
    if self_derived:
        problems.append(f"{self_derived} wiki pages are derived from themselves")
    local_releases = {
        subject for subject, pred, obj in triples
        if pred == RDF_TYPE and obj == SCHEMA + "MusicRelease" and subject.startswith(CP + "id/release/")
    }
    tracked = {subject for subject, pred, _obj in triples if pred == SCHEMA + "track"}
    report["local_releases"] = len(local_releases)
    report["local_releases_without_tracklist"] = len(local_releases - tracked)
    unnamed_recordings = 0
    for match in matched:
        if match.get("mb_type") != "recording" or not match.get("mb_name"):
            continue
        iri = mb("recording", match["mbid"])
        names = {lexical(obj)[0] for subj, pred, obj in triples if subj == iri and pred == SCHEMA + "name"}
        pieces = {part for part, _lang in name_literals(match["mb_name"])}
        if match["mb_name"] not in names and plain(match["mb_name"]) not in names and not pieces <= names:
            unnamed_recordings += 1
    report["matched_recordings_without_name"] = unnamed_recordings
    if unnamed_recordings:
        problems.append(f"{unnamed_recordings} matched recordings have no verified name")
    bmi = CP + "id/name/shaniapedia/Organization/BMI"
    if any(pred in {CP + "artistLabel", SCHEMA + "recordLabel"} and obj == bmi for _subj, pred, obj in triples):
        problems.append("BMI is modeled as a record label")
    exact_names = {lexical(obj)[0] for _subj, pred, obj in triples if pred == SCHEMA + "name" and obj.startswith('"')}
    for required in ("-R-", "KILL THIS LOVE -JP ver.-", "BLACKPINK 2019-2020 WORLD TOUR IN YOUR AREA -TOKYO DOME-"):
        if required not in exact_names:
            problems.append(f"name {required} was altered")
    shania = builder.nodes.get(("shaniapedia", 161), {})
    signatures = [obj for subj, pred, obj in triples if subj == shania.get("person") and pred == CP + "signature"]
    if not any(obj.startswith('"https://') and "Shania_Twain_sig" in obj for obj in signatures):
        problems.append("Shania Twain signature was not transferred")
    aya = builder.pages.get(("aya_nakamura", 145))
    gallery = builder.pages.get(("aya_nakamura", 325))
    if not aya or not gallery or (aya["url"], SCHEMA + "relatedLink", gallery["url"]) not in triples:
        problems.append("Gallery:Aya Nakamura link from Aya Nakamura is missing")
    wiki_home = builder.pages.get(("aya_nakamura", 1))
    if not wiki_home or not gallery or (wiki_home["url"], SCHEMA + "relatedLink", gallery["url"]) not in triples:
        problems.append("Gallery:Aya Nakamura link from the wiki home page is missing")
    descriptions = sum(1 for _subj, pred, _obj in triples if pred == SCHEMA + "description")
    report["descriptions"] = descriptions
    if descriptions == 0:
        problems.append("source descriptions were not transferred")
    iri_signatures = [
        obj for _subj, pred, obj in triples
        if pred == CP + "signature" and not obj.startswith('"')
    ]
    if iri_signatures:
        problems.append("signature values are not literals")
    format_recordings = [
        subject for subject in types
        if "/recording-version/" in subject and subject.rsplit("/", 1)[-1] in {"digital", "physical"}
    ]
    if format_recordings:
        problems.append("distribution formats were modeled as recordings")
    click = builder.nodes.get(("blackpink", 28060), {})
    click_recording = click.get("recording")
    click_durations = {obj for subj, pred, obj in triples if subj == click_recording and pred == SCHEMA + "duration"}
    if '"PT5M18S"^^xsd:duration' in click_durations:
        problems.append("Click physical total was placed on the song recording")
    click_release = click.get("release")
    release_durations = {obj for subj, pred, obj in triples if subj == click_release and pred == SCHEMA + "duration"}
    if '"PT5M18S"^^xsd:duration' not in release_durations:
        problems.append("Click physical total was not kept on the release")
    edition_releases = {
        subject for subject, pred, obj in triples
        if pred == RDF_TYPE and obj == SCHEMA + "MusicRelease" and subject.startswith(CP + "id/release/") and subject.rstrip("/").split("/")[-1].isdigit() and subject.rstrip("/").split("/")[-2].isdigit()
    }
    linked = {obj for _subj, pred, obj in triples if pred == SCHEMA + "albumRelease"}
    unlinked_editions = edition_releases - linked
    report["edition_releases"] = len(edition_releases)
    if unlinked_editions:
        problems.append(f"{len(unlinked_editions)} edition releases are not linked to a release group")
    journal = builder.nodes.get(("aya_nakamura", 153), {})
    brise = builder.nodes.get(("aya_nakamura", 279), {})
    if journal.get("album") and brise.get("work"):
        if (journal["album"], CP + "issuedSingle", brise["work"]) not in triples:
            problems.append("Journal intime is missing its numbered single Brisé")
    why = builder.nodes.get(("shaniapedia", 337), {})
    why_langs = {lexical(obj)[0] for subj, pred, obj in triples if subj == why.get("series") and pred == SCHEMA + "inLanguage"}
    if "English" not in why_langs:
        problems.append("Why Not? with Shania Twain is missing its language")
    why_episodes = {obj for subj, pred, obj in triples if subj == why.get("series") and pred == SCHEMA + "numberOfEpisodes"}
    if '"6"^^xsd:integer' not in why_episodes:
        problems.append("Why Not? with Shania Twain is missing its episode count")
    for code in ("XE", "XW"):
        place = CP + "id/country/" + code
        if SCHEMA + "Country" in types.get(place, set()):
            problems.append(f"MusicBrainz region {code} is typed as a country")
    bad_roles = 0
    for subject, kinds in types.items():
        if SCHEMA + "OrganizationRole" not in kinds:
            continue
        members = [obj for subj, pred, obj in triples if subj == subject and pred == SCHEMA + "member"]
        holders = [subj for subj, pred, obj in triples if pred == SCHEMA + "member" and obj == subject]
        if not members or not holders or any(SCHEMA + "MusicGroup" in types.get(member, set()) for member in members):
            bad_roles += 1
    if bad_roles:
        problems.append(f"{bad_roles} organization roles do not follow the schema.org member pattern")
    addicted = builder.nodes.get(("blackpink", 28178), {})
    click_song = builder.nodes.get(("blackpink", 28060), {})
    click_album = builder.nodes.get(("blackpink", 28071), {})
    previous = {obj for subj, pred, obj in triples if subj == addicted.get("work") and pred == CP + "previousItem"}
    if click_song.get("work") not in previous or click_album.get("album") in previous:
        problems.append("Addicted does not point at Click (song)")
    welcoming = builder.nodes.get(("blackpink", 10569), {})
    welcoming_langs = {lexical(obj)[0] for subj, pred, obj in triples if subj == welcoming.get("series") and pred == SCHEMA + "inLanguage"}
    welcoming_subs = {lexical(obj)[0] for subj, pred, obj in triples if subj == welcoming.get("series") and pred == CP + "subtitleLanguage"}
    if welcoming_langs != {"Korean"} or not {"Chinese", "Japanese", "English"} <= welcoming_subs:
        problems.append("Welcoming Collection languages were not separated from subtitles")
    unknown = mb("artist", "14b63502-e050-4fa6-ba52-c61712b80317")
    if SCHEMA + "Person" in types.get(unknown, set()) or SCHEMA + "MusicGroup" in types.get(unknown, set()):
        problems.append("MusicBrainz artist with unknown type was given a person or group class")
    various = mb("artist", "89ad4ac3-39f7-470e-963a-56509c546377")
    various_names = {lexical(obj)[0] for subj, pred, obj in triples if subj == various and pred == SCHEMA + "name"}
    if "Various Artists" not in various_names or SCHEMA + "Person" in types.get(various, set()) or SCHEMA + "MusicGroup" in types.get(various, set()):
        problems.append("Various Artists was not imported with its MusicBrainz type")
    action = builder.pages.get(("blackpink", 23910))
    if not action or (action["url"], SCHEMA + "relatedLink", builder.wiki_page_url("blackpink", "BLACK PINK Wiki:Action Needed")) not in triples:
        problems.append("unresolved redirect target was not preserved")
    if any(pred == SCHEMA + "name" and lexical(obj)[0] == "BLACK PINK Wiki:Action Needed" for _subj, pred, obj in triples):
        problems.append("unresolved redirect target was turned into an entity")
    if problems:
        raise SystemExit("RDF check failed: " + "; ".join(problems))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Transform extracted Contrepoint data to RDF")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "rdf" / "contrepoint.ttl")
    args = parser.parse_args()
    builder = Builder()
    builder.load()
    builder.build_pages()
    builder.emit_matches()
    builder.emit_musicbrainz()
    builder.emit_display_labels()
    report = check(builder)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    builder.graph.write(str(args.output))
    save_image_cache(builder.image_cache)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
