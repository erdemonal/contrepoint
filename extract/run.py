"""Run the raw-data extraction.

Usage:
  python -m extract.run
  python -m extract.run shaniapedia
  python -m extract.run --delay 0.4
"""

from __future__ import annotations

import argparse

from .pipeline import main_entry
from .wikis import WIKIS


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract Contrepoint wiki raw data")
    parser.add_argument("wikis", nargs="*", choices=sorted(WIKIS), help="Wikis to extract (default: all)")
    parser.add_argument("--delay", type=float, default=0.4, help="Seconds between API requests (default: 0.4)")
    args = parser.parse_args()
    main_entry(args.wikis or list(WIKIS), delay_s=args.delay)


if __name__ == "__main__":
    main()
