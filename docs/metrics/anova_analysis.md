# Two-Way ANOVA for Comparing MPPT Algorithms

!!! note
    This page is an earlier design. The current campaign has panel B at 90 and 57 degrees and
    seven trackers. See the [comparison session](../hardware_v1/automated_session.md#comparison-session).

Two-factor analysis of variance for the comparison harness and the bench benchmark.
`harness/compare_anova.py` implements it. It needs the optional `stats` extra (`uv sync --extra stats`).
The goal is to determine whether
the performance differences observed between five MPPT algorithms (Adaptive P&O is not in this design) are
**statistically significant**, and whether they depend on the operational scenario
(algorithm × condition interaction).

---

## 1. Why an ANOVA is Needed

A single run per algorithm provides only a point estimate, not a distribution.
Without formal statistical testing, we cannot rigorously claim in a paper or thesis
that "Algorithm X performs significantly better than Algorithm Y" - only that
"under this specific seed and run, X captured more energy than Y".

The two-way ANOVA answers three critical scientific questions:

1. **Main effect A (Algorithm):** Is there a statistically significant difference
   between at least one pair of algorithms, averaged across all test scenarios?
2. **Main effect B (Condition / Scenario):** Does the environmental scenario
   (single peak, partial shading) significantly affect tracking
   performance?
3. **Interaction A×B (Algorithm × Scenario):** Does an algorithm's relative
   advantage depend on the condition? (e.g. P&O is competitive under uniform full
   sun but degrades under partial shading - this is a direct interaction effect).

---

## 2. Experimental Design

### 2.1. Factors and Levels

| Factor | Type | Levels | Description |
|---|---|---|---|
| **Factor A - Algorithm** | Between-subjects | 5 levels | `P&O`, `InCond`, `Fuzzy`, `Scan&Track`, `PSO` |
| **Factor B - Scenario** | Within-subjects / Environmental | 2 levels | Defined below (§2.2) |

!!! note
    The design is a **full factorial**: every combination of (Algorithm × Scenario)
    is executed with $N \ge 5\text{ to }10$ repetitions.

### 2.2. The Two Planned Benchmark Scenarios (Factor B)

To directly align with the experimental bench campaign, Factor B is defined by the
two planned physical scenarios:

| Level | Scenario Name | Physical Setup | What It Tests |
|---|---|---|---|
| **B₁** | **Uniform Steady (Single Peak)** | Both panels @ $90^\circ$, constant lamp power | Baseline steady-state efficiency ($\eta_{ss}$), lock-on speed ($T_c$), and voltage ripple ($\Delta V_{pp}$). |
| **B₂** | **Static Partial Shading (Multi-Peak)** | Panel A @ $90^\circ$, Panel B @ $45^\circ$, constant lamp power | Susceptibility to local-maximum traps ($D_{trap}$), global search capability, and GMPP hit rate ($HR_{GMPP}$). |

### 2.3. Dependent Variables

A separate two-way ANOVA can be computed for each primary metric of interest:

| Metric | Symbol | Type | Primary Role in ANOVA |
|---|:---:|---|---|
| **Steady-State Efficiency** | $\eta_{ss}$ | Continuous, $[0, 1]$ | **Primary Headline Metric** |
| **Normalized RMSE** | $nRMSE$ | Continuous, $\ge 0$ | Steady-state tracking precision |
| **Transient Energy Loss** | $E_{loss}$ | Continuous, $\ge 0$ | Search transient penalty (Joules) |
| **Convergence Time** | $T_c$ | Continuous, $\ge 0$ | Transient responsiveness |

!!! warning
    The GMPP hit rate ($HR_{GMPP}$) is a **proportion** / binary outcome (success/trap).
    An ANOVA on raw proportions violates normality assumptions. For $HR_{GMPP}$, use
    a logistic regression model (generalized linear model with logit link) or Fisher's
    exact test across algorithms.

### 2.4. Sources of Repetitions ($N \ge 5\text{ to }10$)

To satisfy ANOVA variance requirements, each cell must have genuine variability:

| Algorithm Class | Mechanism for Generating Repetitions |
|---|---|
| **Stochastic (PSO)** | Vary RNG seed: $\text{seed} \in \{0, 1, \dots, N-1\}$. |
| **Local Trackers (P&O, InCond, Fuzzy)** | Vary starting duty: $D_0 \in \{0.20, 0.25, 0.35, 0.45, 0.50\}$ + natural bench electrical sensor noise. |
| **Deterministic Global (Scan&Track)** | Repeated runs across the physical profile with bench electrical sensor noise and slight lamp thermal drift. |

---

## 3. Data Pipeline & Verification of Assumptions

### 3.1. Assumptions Check

Before the parametric ANOVA, the script checks:

1. **Normality of Residuals:** Shapiro-Wilk test (`scipy.stats.shapiro`) on model residuals.
2. **Homoscedasticity (Equal Variances):** Levene's test (`scipy.stats.levene`) across groups.

Decision flow:

- If the Shapiro-Wilk test passes ($p > 0.05$) and Levene's test passes: two-way parametric ANOVA, Type II sum of
  squares.
- If Shapiro-Wilk passes but Levene's test fails: with a balanced design ($N \ge 5$ per cell) use a robust two-way
  ANOVA (the central limit theorem applies). With fewer repetitions, use the non-parametric path.
- If Shapiro-Wilk fails: non-parametric analysis (Kruskal-Wallis or Aligned Rank Transform).
- Parametric path with $p < 0.05$: Tukey HSD pairwise comparisons. Non-parametric path with $p < 0.05$: Dunn post-hoc
  test with Bonferroni correction.
- Otherwise: no statistically significant difference.

### 3.2. What the script does differently

- It always writes the Type II ANOVA table, and flags the result when an assumption fails.
- The assumptions fail when Shapiro-Wilk fails, or when Levene fails with fewer than 5 runs per cell.
- Then it uses Kruskal-Wallis and Dunn (Bonferroni) on the algorithm factor. It does not do an
  Aligned Rank Transform.
- It runs Tukey HSD on all scenarios pooled, and again inside each scenario.

---

## 4. Plots

1. **Interaction plot:** mean metric against scenario, one line per algorithm.
2. **Boxplots per cell.**
3. **Tukey HSD heatmap:** pairwise p-values.

All three are in `anova_interaction.png`.

---

## 5. Usage and outputs

```bash
uv run mpp-sdk compare-anova                          # simulate the runs, then analyse
uv run mpp-sdk compare-anova --csv metrics.csv        # analyse bench runs
uv run mpp-sdk compare-anova --csv metrics.csv \
    --metric nrmse --algorithm-col algorithm --scenario-col b_angle
```

- The CSV has one row per run: an algorithm column, a scenario column and the metric column.
- The simulation uses the two scenarios of §2.2. Repetitions change the start duty, the PSO seed and the noise seed.
- The default output folder is `harness/output/`:
  - `anova_data.csv`: written only when the script simulates the runs.
  - `anova_table.csv`, `anova_tukey.csv`.
  - `anova_interaction.png`.

---

## 6. References

- Montgomery, D.C. (2017). *Design and Analysis of Experiments*, 9th ed. Wiley.
- Yang, B. et al. (2023). *State-of-the-art review of MPPT techniques for hybrid PV-TEG systems.* Global Energy
  Interconnection, 6(5), 567–591. (Table 4 uses ANOVA for algorithm benchmarking).
- [metrics_analysis.md](metrics_analysis.md) - Detailed formulation of metrics.
- [metrics_summary.md](metrics_summary.md) - Complete metrics catalogue and selection.
