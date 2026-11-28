"""Build the PDF measurement report of one bench session.

Run with::

    uv run mpp-sdk session-report SESSION_ID -o report.pdf
    uv run mpp-sdk session-report --from-dir data/bench/two_panels_50R_20261017 -o report.pdf

Needs a system TeX Live (see docs/hardware_v1/session_report.md).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mpp_sdk.reports import (
    ReportError,
    build_session_report,
    load_from_directory,
    load_from_libraries,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="mpp-sdk session-report", description=__doc__.split("\n")[0]
    )
    parser.add_argument("session_id", nargs="?", help="id of a session in the session library")
    parser.add_argument(
        "--from-dir", type=Path, help="folder with session.json, curve_*.json, run_*.json"
    )
    parser.add_argument(
        "-o", "--output", type=Path, default=Path("report.pdf"), help="PDF to write"
    )
    parser.add_argument("--keep-tex", type=Path, help="also copy the .tex project to this folder")
    args = parser.parse_args()
    if bool(args.session_id) == bool(args.from_dir):
        parser.error("give a session id or --from-dir, not both")
    try:
        if args.from_dir:
            loaded = load_from_directory(args.from_dir)
        else:
            loaded = load_from_libraries(args.session_id)
        path = build_session_report(*loaded, args.output, keep_tex_dir=args.keep_tex)
    except ReportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    print(path)


if __name__ == "__main__":
    main()
