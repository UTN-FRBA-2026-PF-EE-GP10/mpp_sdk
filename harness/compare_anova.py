"""Two-way ANOVA (algorithm x scenario) with Tukey HSD.

Design: ``docs/metrics/anova_analysis.md``. Reads a CSV with one row per run,
or makes one from the simulation harness when ``--csv`` is not given. Needs
the ``stats`` extra (statsmodels).

Run with::

    uv run mpp-sdk compare-anova
    uv run mpp-sdk compare-anova --csv metrics.csv --scenario-col b_angle --metric eta_ss

Writes ``anova_data.csv`` (simulation only), ``anova_table.csv``,
``anova_tukey.csv`` and ``anova_interaction.png``.

In simulation, a repetition changes the start duty, the PSO seed and the seed of
a small measurement noise, so that each cell has some spread.
"""

from __future__ import annotations

import argparse
import csv
import itertools
from pathlib import Path

import numpy as np

import mpp_sdk
from harness import common
from harness.compare_bank import FULL, SHADED
from harness.panel_config import CONTROL_PERIOD_MS, I_MAX, V_IN_MAX

# The five levels of the design; Adaptive P&O is not part of it.
ALGORITHMS = ("P&O", "InCond", "Fuzzy", "Scan&Track", "PSO")
SCENARIOS = {"single peak": FULL, "partial shade": SHADED}
START_DUTIES = (0.20, 0.25, 0.35, 0.45, 0.50)
REPS = 10
N_STEPS = 2000
NOISE_FS = 0.001  # noise sigma as a fraction of full scale
TAIL = 0.30  # same tail window as the session report
ALPHA = 0.05


def simulate(reps: int = REPS, n_steps: int = N_STEPS) -> list[dict]:
    """One row per (algorithm, scenario, repetition) from the dynamic harness."""
    conditions = common.build_conditions(SCENARIOS.values())
    rows = []
    for rep in range(reps):
        specs = {s.label: s for s in common.algorithm_specs(pso_particles=8, pso_seed=rep)}
        d0 = START_DUTIES[rep % len(START_DUTIES)]
        for scenario, irr in SCENARIOS.items():
            p_mpp = conditions[irr][1]
            for name in ALGORITHMS:
                v, i, _ = common.run_schedule(
                    specs[name].make,
                    [(irr, n_steps, None)],
                    conditions,
                    initial_duty=d0,
                    noise_v_std=NOISE_FS * V_IN_MAX,
                    noise_i_std=NOISE_FS * I_MAX,
                    noise_seed=rep,
                )
                p = v * i
                last_n = max(1, round(TAIL * p.size))
                t = np.arange(p.size) * CONTROL_PERIOD_MS * 1e-3
                rows.append(
                    {
                        "algorithm": name,
                        "scenario": scenario,
                        "rep": rep,
                        "d0": d0,
                        "eta_ss": mpp_sdk.metrics.final_efficiency(p, p_mpp, last_n),
                        "nrmse": mpp_sdk.metrics.nrmse(p, p_mpp, last_n),
                        "e_loss_j": mpp_sdk.metrics.transient_energy_loss(p, p_mpp, t),
                        "settling_s": mpp_sdk.metrics.settling_time(p, p_mpp, times=t),
                    }
                )
    return rows


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_rows(path: Path, algorithm_col: str, scenario_col: str, metric: str) -> list[dict]:
    """Rows as ``{algorithm, scenario, value}``. Rows with no metric value are dropped."""
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = {algorithm_col, scenario_col, metric} - set(reader.fieldnames or ())
        if missing:
            raise SystemExit(f"{path.name} has no column(s): {', '.join(sorted(missing))}")
        rows, dropped = [], 0
        for r in reader:
            try:
                value = float(r[metric])
            except TypeError, ValueError:
                value = float("nan")
            if np.isfinite(value):
                rows.append(
                    {"algorithm": r[algorithm_col], "scenario": r[scenario_col], "value": value}
                )
            else:
                dropped += 1
    if dropped:
        print(f"Dropped {dropped} row(s) with no {metric} value.")
    return rows


def dunn(groups: dict[str, list[float]]) -> list[tuple[str, str, float]]:
    """Dunn pairwise test with tie correction and Bonferroni adjustment."""
    from scipy.stats import norm, rankdata

    values = np.concatenate([groups[k] for k in groups])
    ranks = rankdata(values)
    n = values.size
    _, counts = np.unique(values, return_counts=True)
    variance = n * (n + 1) / 12 - np.sum(counts**3 - counts) / (12 * (n - 1))
    mean_rank, size, start = {}, {}, 0
    for name, group in groups.items():
        size[name] = len(group)
        mean_rank[name] = ranks[start : start + size[name]].mean()
        start += size[name]
    pairs = list(itertools.combinations(groups, 2))
    out = []
    for a, b in pairs:
        se = np.sqrt(variance * (1 / size[a] + 1 / size[b]))
        p = 2 * norm.sf(abs(mean_rank[a] - mean_rank[b]) / se) if se else 1.0
        out.append((a, b, min(1.0, float(p) * len(pairs))))
    return out


def analyse(rows: list[dict]) -> dict:
    """ANOVA table (Type II), assumption tests and Tukey pairs for tidy rows."""
    try:
        import pandas as pd
        from scipy import stats
        from statsmodels.formula.api import ols
        from statsmodels.stats.anova import anova_lm
        from statsmodels.stats.multicomp import pairwise_tukeyhsd
    except ImportError as exc:
        raise SystemExit("compare-anova needs the 'stats' extra: uv sync --extra stats") from exc

    df = pd.DataFrame(rows)
    cells = df.groupby(["algorithm", "scenario"])["value"]
    n_cells = df["algorithm"].nunique() * df["scenario"].nunique()
    if df["algorithm"].nunique() < 2 or df["scenario"].nunique() < 2:
        raise SystemExit("need at least 2 algorithms and 2 scenarios")
    if cells.ngroups < n_cells or cells.size().min() < 2:
        raise SystemExit("need at least 2 runs for every algorithm and scenario")

    model = ols("value ~ C(algorithm) * C(scenario)", data=df).fit()
    table = anova_lm(model, typ=2)
    table["mean_sq"] = table["sum_sq"] / table["df"]
    shapiro = float(stats.shapiro(model.resid).pvalue)
    levene = float(stats.levene(*[g.to_numpy() for _, g in cells]).pvalue)
    # Unequal variances are tolerated only with at least 5 runs per cell.
    parametric = shapiro > ALPHA and (levene > ALPHA or cells.size().min() >= 5)

    # Tukey over all runs, then per scenario: the pooled one hides an interaction.
    tukey = []
    for scope, part in [("all", df), *df.groupby("scenario")]:
        res = pairwise_tukeyhsd(part["value"], part["algorithm"], alpha=ALPHA)
        pairs = itertools.combinations(res.groupsunique, 2)
        for (a, b), diff, p, reject in zip(
            pairs, res.meandiffs, res.pvalues, res.reject, strict=True
        ):
            tukey.append(
                {
                    "scenario": scope,
                    "a": a,
                    "b": b,
                    "mean_diff": float(diff),
                    "p": float(p),
                    "significant": bool(reject),
                }
            )

    nonparametric = None
    if not parametric:
        groups = {k: g.to_numpy() for k, g in df.groupby("algorithm")["value"]}
        nonparametric = {
            "kruskal_p": float(stats.kruskal(*groups.values()).pvalue),
            "dunn": dunn(groups),
        }
    return {
        "df": df,
        "table": table,
        "shapiro_p": shapiro,
        "levene_p": levene,
        "parametric": parametric,
        "tukey": tukey,
        "nonparametric": nonparametric,
    }


def plot(result: dict, metric: str, path: Path) -> None:
    """Interaction plot, box plot per cell and Tukey p-value matrix."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    df = result["df"]
    algorithms = sorted(df["algorithm"].unique())
    scenarios = sorted(df["scenario"].unique())
    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(16, 4.5))
    means = df.groupby(["algorithm", "scenario"])["value"].mean()
    for name in algorithms:
        ax1.plot(scenarios, [means[name, s] for s in scenarios], "o-", label=name)
    ax1.set_title("Interaction")
    ax1.set_ylabel(f"mean {metric}")
    ax1.legend(fontsize=8)

    labels, data = [], []
    for (name, scenario), group in df.groupby(["algorithm", "scenario"]):
        labels.append(f"{name} / {scenario}")
        data.append(group["value"].to_numpy())
    ax2.boxplot(data, tick_labels=labels)
    ax2.tick_params(axis="x", rotation=90, labelsize=7)
    ax2.set_title("Runs per cell")

    matrix = np.full((len(algorithms), len(algorithms)), np.nan)
    for r in result["tukey"]:
        if r["scenario"] == "all":
            i, j = algorithms.index(r["a"]), algorithms.index(r["b"])
            matrix[i, j] = matrix[j, i] = r["p"]
    image = ax3.imshow(matrix, vmin=0, vmax=ALPHA * 2, cmap="viridis_r")
    ax3.set_xticks(range(len(algorithms)), algorithms, rotation=90, fontsize=8)
    ax3.set_yticks(range(len(algorithms)), algorithms, fontsize=8)
    ax3.set_title("Tukey p (all scenarios)")
    fig.colorbar(image, ax=ax3, extend="max")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csv", type=Path, help="one row per run (default: simulate)")
    ap.add_argument("--metric", default="eta_ss")
    ap.add_argument("--algorithm-col", default="algorithm")
    ap.add_argument("--scenario-col", default="scenario", help="for example b_angle")
    ap.add_argument("--reps", type=int, default=REPS, help="simulation only")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).parent / "output")
    args = ap.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    path = args.csv
    columns = (args.algorithm_col, args.scenario_col)
    if path is None:
        path = args.out_dir / "anova_data.csv"
        write_csv(path, simulate(args.reps))
        columns = ("algorithm", "scenario")
    result = analyse(read_rows(path, *columns, args.metric))

    table = result["table"]
    table.to_csv(args.out_dir / "anova_table.csv")
    write_csv(args.out_dir / "anova_tukey.csv", result["tukey"])
    plot(result, args.metric, args.out_dir / "anova_interaction.png")

    print(f"Two-way ANOVA of {args.metric} (Type II)\n{table.to_string()}\n")
    print(f"Shapiro-Wilk on residuals: p = {result['shapiro_p']:.3g}")
    print(f"Levene across cells: p = {result['levene_p']:.3g}")
    if result["parametric"]:
        print("Assumptions hold: use the ANOVA table and Tukey (anova_tukey.csv).")
    else:
        np_result = result["nonparametric"]
        print("Assumptions fail: do not trust the parametric p-values.")
        print(f"Kruskal-Wallis on algorithm: p = {np_result['kruskal_p']:.3g}")
        print("Dunn with Bonferroni:")
        for a, b, p in np_result["dunn"]:
            print(f"  {a} vs {b}: p = {p:.3g}")
    print(f"\nOutputs in {args.out_dir}")


if __name__ == "__main__":
    main()
