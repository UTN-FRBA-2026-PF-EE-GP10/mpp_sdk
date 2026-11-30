"""Non-parametric tests demo: a worked example and exact against chi-square.

Prints the paired analysis of a small table of invented numbers (they only
illustrate the arithmetic, they are not measurements). Then plots the exact
p-value of the Friedman test next to its chi-square approximation, for tables
that go from no agreement between blocks to full agreement.

Run with::

    uv run examples/nonparametric_demo.py
"""

from itertools import combinations

import matplotlib.pyplot as plt

from mpp_sdk import nonparametric as npm

TREATMENTS = ["P&O", "Scan&Track", "PSO"]
# Steady-state efficiency in percent, one row for each block. Invented numbers.
TABLE = [
    [99.1, 99.6, 99.4],
    [98.8, 99.5, 99.0],
    [99.0, 99.7, 99.5],
]
DECIMALS = 1  # the table is given to one decimal

PLOT_BLOCKS = 10
PLOT_TREATMENTS = 3


def print_worked_example():
    result = npm.friedman(TABLE, decimals=DECIMALS)
    approx = npm.friedman(TABLE, decimals=DECIMALS, method="chi2")
    print(f"Friedman, n = {result.n} blocks, k = {result.k} treatments")
    print(f"  rank sums : {dict(zip(TREATMENTS, result.rank_sums, strict=True))}")
    print(f"  statistic : {result.statistic:.3f}")
    print(f"  p exact   : {result.p_value:.4f}")
    print(f"  p chi2    : {approx.p_value:.4f}")

    pairs = list(combinations(range(len(TREATMENTS)), 2))
    tests = []
    for a, b in pairs:
        differences = npm.paired_differences([r[a] for r in TABLE], [r[b] for r in TABLE])
        tests.append(
            (
                npm.wilcoxon_signed_rank(differences, decimals=DECIMALS),
                npm.hodges_lehmann(differences, decimals=DECIMALS),
            )
        )
    adjusted = npm.holm([test.p_value for test, _ in tests]).adjusted
    print("Pairs (second minus first): Wilcoxon p, Holm p, Hodges-Lehmann difference")
    for (a, b), (test, shift), p_holm in zip(pairs, tests, adjusted, strict=True):
        name = f"{TREATMENTS[b]} - {TREATMENTS[a]}"
        print(f"  {name:<18} {test.p_value:.3f}  {p_holm:.3f}  {shift.estimate:+.2f}")
    print("  With three blocks the smallest two-sided p is 2 / 2^3 = 0.25.")


def agreement_tables():
    """Tables where `j` blocks rank the treatments one way and the rest the other way."""
    order = list(range(PLOT_TREATMENTS))
    for j in range(PLOT_BLOCKS // 2, PLOT_BLOCKS + 1):
        yield [order] * j + [order[::-1]] * (PLOT_BLOCKS - j)


def main():
    print_worked_example()

    statistics, exact, approx = [], [], []
    for table in agreement_tables():
        e = npm.friedman(table, decimals=None, method="exact")
        c = npm.friedman(table, decimals=None, method="chi2")
        statistics.append(e.statistic)
        exact.append(e.p_value)
        approx.append(c.p_value)

    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.semilogy(statistics, exact, "o-", label="exact")
    ax.semilogy(statistics, approx, "s--", label=f"chi-square, {PLOT_TREATMENTS - 1} df")
    ax.axhline(0.05, color="grey", lw=0.8, ls=":")
    ax.set_xlabel("Friedman statistic")
    ax.set_ylabel("p-value")
    ax.set_title(f"Friedman test, {PLOT_BLOCKS} blocks by {PLOT_TREATMENTS} treatments")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend()
    fig.tight_layout()
    plt.show()


if __name__ == "__main__":
    main()
