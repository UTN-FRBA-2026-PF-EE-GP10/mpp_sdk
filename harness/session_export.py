"""Export one bench session as a scrubbed folder for `data/bench/`.

Run with::

    uv run mpp-sdk session-export SESSION_ID --out data/bench/NAME
    uv run mpp-sdk session-export --from-dir some/folder --out data/bench/NAME

The scanner is a net, not a guarantee. Read the README and a few records
before you commit (see data/README.md).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mpp_sdk.reports import ReportError, load_from_directory, load_from_libraries
from mpp_sdk.sessions.export import BundleError, export_session_bundle


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="mpp-sdk session-export", description=__doc__.split("\n")[0]
    )
    parser.add_argument("session_id", nargs="?", help="id of a session in the session library")
    parser.add_argument(
        "--from-dir", type=Path, help="folder with session.json, curve_*.json, run_*.json"
    )
    parser.add_argument("--out", type=Path, required=True, help="folder to write")
    parser.add_argument("--name", help="bundle name (default: the folder name)")
    parser.add_argument(
        "--keep-operator", action="store_true", help="keep the operator field (default: empty)"
    )
    parser.add_argument("--overwrite", action="store_true", help="replace a non-empty folder")
    args = parser.parse_args()
    if bool(args.session_id) == bool(args.from_dir):
        parser.error("give a session id or --from-dir, not both")
    notes: list[str] = []
    try:
        if args.from_dir:
            loaded = load_from_directory(args.from_dir)
        else:
            loaded = load_from_libraries(args.session_id)
        out = export_session_bundle(
            *loaded,
            args.out,
            name=args.name,
            keep_operator=args.keep_operator,
            overwrite=args.overwrite,
            report=notes,
        )
    except (ReportError, BundleError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    for path in sorted(out.iterdir()):
        print(path.name)
    for line in notes:
        print(line)
    print("scanner: clean (it is a net, not a guarantee: read the README before you commit)")
    print(out)


if __name__ == "__main__":
    main()
