"""Extract main-namespace pages from the three Contrepoint wikis.

Usage:
  python -m extract.run                 # all wikis
  python -m extract.run shaniapedia     # one wiki
  python -m extract.run --delay 0.3
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .client import MediaWikiClient
from .wikis import WIKIS

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "raw"


def extract_wiki(name: str, delay_s: float) -> None:
    meta = WIKIS[name]
    out_dir = DATA_DIR / name
    out_dir.mkdir(parents=True, exist_ok=True)
    pages_path = out_dir / "pages.jsonl"
    index_path = out_dir / "index.json"
    meta_path = out_dir / "meta.json"

    client = MediaWikiClient(meta["api"], delay_s=delay_s)
    stats = client.site_stats()
    print(f"[{name}] site stats: {stats.get('articles')} articles, {stats.get('pages')} pages")

    pages = list(client.iter_all_pages(namespace=0))
    print(f"[{name}] listed {len(pages)} main-namespace pages")

    with index_path.open("w", encoding="utf-8") as f:
        json.dump(pages, f, ensure_ascii=False, indent=2)

    with meta_path.open("w", encoding="utf-8") as f:
        json.dump(
            {
                "wiki": name,
                "host": meta["host"],
                "api": meta["api"],
                "base": meta["base"],
                "extracted_at": datetime.now(timezone.utc).isoformat(),
                "site_statistics": stats,
                "main_namespace_pages": len(pages),
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    done_titles: set[str] = set()
    if pages_path.exists():
        with pages_path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                done_titles.add(json.loads(line)["title"])
        print(f"[{name}] resuming; {len(done_titles)} pages already saved")

    mode = "a" if done_titles else "w"
    failures: list[dict[str, str]] = []

    with pages_path.open(mode, encoding="utf-8") as out:
        for i, page in enumerate(pages, start=1):
            title = page["title"]
            if title in done_titles:
                continue
            try:
                parsed = client.parse_page(title)
                record = {
                    "pageid": page.get("pageid") or parsed.get("pageid"),
                    "title": title,
                    "ns": page.get("ns", 0),
                    "url": meta["base"] + title.replace(" ", "_"),
                    **{k: v for k, v in parsed.items() if k not in {"pageid", "title"}},
                }
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                out.flush()
            except Exception as exc:  # noqa: BLE001 — keep extracting other pages
                failures.append({"title": title, "error": str(exc)})
                print(f"[{name}] FAIL {title}: {exc}", file=sys.stderr)

            if i % 25 == 0 or i == len(pages):
                print(f"[{name}] {i}/{len(pages)} pages processed")

    if failures:
        fail_path = out_dir / "failures.json"
        with fail_path.open("w", encoding="utf-8") as f:
            json.dump(failures, f, ensure_ascii=False, indent=2)
        print(f"[{name}] {len(failures)} failures written to {fail_path}")

    print(f"[{name}] done → {pages_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract Contrepoint wiki pages")
    parser.add_argument(
        "wikis",
        nargs="*",
        choices=sorted(WIKIS),
        help="Wikis to extract (default: all)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.5,
        help="Seconds between API requests (default: 0.5)",
    )
    args = parser.parse_args()
    targets = args.wikis or list(WIKIS)
    for name in targets:
        extract_wiki(name, delay_s=args.delay)


if __name__ == "__main__":
    main()
