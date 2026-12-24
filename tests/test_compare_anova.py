"""`harness/compare_anova.py` on a synthetic CSV. No simulation."""

from __future__ import annotations

import pytest

pytest.importorskip("statsmodels")

from harness import compare_anova  # noqa: E402


def test_csv_with_custom_columns(tmp_path):
    noise = (0.000, 0.004, -0.003, 0.002, -0.002)
    lines = ["algo,b_angle,eta_ss"]
    for algo, base in (("P&O", 0.90), ("PSO", 0.98)):
        for angle, drop in ((90, 0.0), (45, 0.05 if algo == "P&O" else 0.0)):
            lines += [f"{algo},{angle},{base - drop + e}" for e in noise]
    lines.append("PSO,45,")  # no value: dropped
    data = tmp_path / "metrics.csv"
    data.write_text("\n".join(lines) + "\n")

    compare_anova.main(
        ["--csv", str(data), "--algorithm-col", "algo", "--scenario-col", "b_angle"]
        + ["--out-dir", str(tmp_path)]
    )

    table = (tmp_path / "anova_table.csv").read_text()
    assert "C(algorithm):C(scenario)" in table
    result = compare_anova.analyse(compare_anova.read_rows(data, "algo", "b_angle", "eta_ss"))
    assert result["table"].loc["C(algorithm)", "PR(>F)"] < 0.001
    assert [r["significant"] for r in result["tukey"]] == [True, True, True]
    assert (tmp_path / "anova_interaction.png").stat().st_size > 0
