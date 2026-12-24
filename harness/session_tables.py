"""Rebuild metrics.csv and stats.csv of one session.

Run with::

    uv run mpp-sdk session-tables SESSION_ID --out tables
    uv run mpp-sdk session-tables --from-dir session_bundle --out session_bundle
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mpp_sdk.reports import ReportError, load_from_directory, load_from_libraries
from mpp_sdk.reports.campaign import csv_files


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="mpp-sdk session-tables", description=__doc__.split("\n")[0]
    )
    parser.add_argument("session_id", nargs="?", help="id of a session in the session library")
    parser.add_argument(
        "--from-dir", type=Path, help="folder with session.json, curve_*.json, run_*.json"
    )
    parser.add_argument("--out", type=Path, required=True, help="folder to write")
    args = parser.parse_args()
    if bool(args.session_id) == bool(args.from_dir):
        parser.error("give a session id or --from-dir, not both")
    try:
        if args.from_dir:
            loaded = load_from_directory(args.from_dir)
        else:
            loaded = load_from_libraries(args.session_id)
    except ReportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in csv_files(*loaded).items():
        (args.out / name).write_text(text, encoding="utf-8")
        print(args.out / name)


if __name__ == "__main__":
    main()
