"""Single entry point (``mpp-sdk``) for every harness/example/script.

Each command maps to the ``main()`` of a script under ``harness/``,
``examples/`` or ``scripts/`` (or ``main.py``). Each script stays
directly runnable on its own (``python harness/compare_static.py``,
``python main.py``, ...) — this dispatcher is a second, discoverable way to
reach the same entry points, not a replacement. Run ``mpp-sdk --help`` (or
``python -m harness --help``) to list everything.
"""

import argparse
import importlib
import sys
from collections.abc import Sequence

# subcommand -> (module path, does the script parse its own argv?)
_COMMANDS: dict[str, tuple[str, bool]] = {
    "compare-static": ("harness.compare_static", False),
    "compare-dynamic": ("harness.compare_dynamic", False),
    "compare-cyclic": ("harness.compare_cyclic", False),
    "compare-noise": ("harness.compare_noise", False),
    "compare-bench-like": ("harness.compare_bench_like", False),
    "compare-rescan": ("harness.compare_rescan", False),
    "compare-bank": ("harness.compare_bank", False),
    "compare-seeds": ("harness.compare_seeds", False),
    "compare-measured": ("harness.compare_measured", False),
    "compare-anova": ("harness.compare_anova", True),
    "compare-hardware": ("harness.compare_hardware", False),
    "thesis-results": ("scripts.make_thesis_results", True),
    "animate": ("harness.animate", True),
    "snapshot": ("harness.snapshot", False),
    "pvlib-demo": ("examples.pvlib_demo", False),
    "export-plecs": ("scripts.export_iv_plecs", False),
    "spi-test": ("scripts.spi_test", True),
    "curve-tracer-web": ("scripts.curve_tracer_server", True),
    "curve-tracer-bench-test": ("scripts.curve_tracer_bench_test", True),
    "run-algorithm": ("scripts.run_algorithm", True),
    "plot-run": ("scripts.plot_run", True),
    "session-report": ("harness.session_report", True),
    "session-export": ("harness.session_export", True),
    "session-tables": ("harness.session_tables", True),
    "quickstart": ("main", False),
}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mpp-sdk",
        description="Run any mpp-sdk harness script, demo, or utility from one place.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="command")
    for name, (module_path, _) in _COMMANDS.items():
        subparsers.add_parser(name, help=module_path)
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)

    # Commands that parse their own argv (True in _COMMANDS) get their
    # remaining args forwarded untouched. This is done by hand rather than
    # via argparse subparsers + nargs=REMAINDER: that combination mishandles
    # "-"-prefixed tokens (a known argparse limitation - REMAINDER on a
    # subparser doesn't reliably capture them), so anything past the command
    # name is never even shown to this wrapper's own parser.
    if argv and argv[0] in _COMMANDS and _COMMANDS[argv[0]][1]:
        command, rest = argv[0], argv[1:]
    else:
        command, rest = _build_parser().parse_args(argv).command, []

    module_path, forwards_argv = _COMMANDS[command]
    module = importlib.import_module(module_path)
    if not forwards_argv:
        module.main()
        return

    # The target script reads sys.argv itself (argparse with no explicit
    # `args=`), so it must be swapped in for the call - restored afterward
    # since main() is a plain importable function, not just a __main__
    # entry point (the test suite calls it directly), and must not leave a
    # stale sys.argv behind for whatever runs next in the same process.
    saved_argv = sys.argv
    sys.argv = [module_path, *rest]
    try:
        module.main()
    finally:
        sys.argv = saved_argv


if __name__ == "__main__":
    main()
