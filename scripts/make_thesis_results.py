"""Build the thesis figures and tables from the committed data in ``data/bench``.

No random input: the only stochastic algorithm (PSO) has a fixed seed, and PDF
dates are fixed, so two runs give the same files.

Usage::

    uv run mpp-sdk thesis-results [--out-dir harness/output/thesis]
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from mpp_sdk.curves import library as curve_library
from mpp_sdk.reports import analysis, figures
from mpp_sdk.runs import library as run_library
from scripts import check_rin_model, make_two_peak_results

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "data" / "bench"

HEADER = (
    "session",
    "run",
    "algorithm",
    "curve",
    "P_mpp [W]",
    "eta_ss [%]",
    "settling [s]",
    "nRMSE [%]",
    "ripple [V]",
    "aborted",
)


def session_results(folder: Path, out: Path) -> list[tuple[str, ...]]:
    """Figures of one bench folder and one table row per graded run."""
    curves = {p.stem: curve_library.load(p) for p in sorted(folder.glob("curve_*.json"))}
    runs = {p.stem: run_library.load(p) for p in sorted(folder.glob("run_*.json"))}
    colors = figures.algorithm_colors([r.algorithm for r in runs.values()])
    rows = []
    for name, curve in curves.items():
        figures.plot_curve(curve, out / f"{folder.name}_{name}.pdf")
        graded = []
        for run_id, run in runs.items():
            if analysis.resolve_reference(run, curves) != name:
                continue
            m = analysis.run_metrics(run_id, run, curve)
            if m is None:
                continue
            graded.append((run_id, run))
            settling = "never" if m.settling_s is None else f"{m.settling_s:.2f}"
            rows.append(
                (
                    folder.name,
                    run_id,
                    run.algorithm,
                    name,
                    f"{m.p_mpp:.2f}",
                    f"{m.eta_ss * 100:.1f}",
                    settling,
                    f"{m.nrmse * 100:.1f}",
                    f"{m.ripple_v:.2f}",
                    "yes" if run.aborted else "no",
                )
            )
        if graded:
            p_mpp = analysis.curve_facts(curve).p_max
            figures.plot_power_time(graded, p_mpp, colors, out / f"{folder.name}_{name}_power.pdf")
            figures.plot_trajectories(
                curve, graded, colors, out / f"{folder.name}_{name}_trajectories.pdf"
            )
    return rows


def markdown_table(header: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
    lines = [header, ("---",) * len(header), *rows]
    return "".join(f"| {' | '.join(r)} |\n" for r in lines)


def build(out: Path, bench: Path = BENCH) -> None:
    os.environ["SOURCE_DATE_EPOCH"] = "0"  # matplotlib stamps PDFs with the time otherwise
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for folder in sorted(p for p in bench.iterdir() if p.is_dir()):
        rows += session_results(folder, out)
    (out / "runs_table.md").write_text(markdown_table(HEADER, rows), encoding="utf-8")

    points = check_rin_model.evaluate(check_rin_model.load_points(sorted(bench.glob("duty_*.csv"))))
    if points:
        (out / "rin_table.txt").write_text(
            f"{check_rin_model.format_table(points)}\n{check_rin_model.summarize(points)}\n",
            encoding="utf-8",
        )
        check_rin_model.make_plot(points, out / "rin_model.png")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out-dir", type=Path, default=ROOT / "harness" / "output" / "thesis")
    args = ap.parse_args(argv)
    build(args.out_dir)
    make_two_peak_results.main(["--out-dir", str(args.out_dir)])
    print(f"Outputs in {args.out_dir}")


if __name__ == "__main__":
    main()
