"""Paired non-parametric tests for comparing treatments over complete blocks.

A session planned by passes gives, for one metric, a table of ``n`` blocks
(passes) by ``k`` treatments (algorithms): one value for each treatment in each
block. The functions here test and estimate differences between treatments from
that table without assuming normality. They only compute: building the table
from a session and reporting the outcome belong to the caller.

Plain stdlib only (no numpy). The exact p-values are ratios of integer counts,
and Python integers do not overflow.

Conventions
-----------
- ``blocks[i][j]`` is the value of treatment ``j`` in block ``i``.
- ``differences`` is one value for each block, ``y - x`` for two treatments
  (see :func:`paired_differences`).
- ``decimals`` is required wherever values are compared. Values are rounded to
  that many decimals before ties and zeros are decided, so the caller declares
  the resolution of the metric. ``decimals=None`` compares the floats as they
  are: two values that differ in the last bit are then not tied.
- Missing values are never filled in. ``None``, NaN and infinite values raise
  ``ValueError``. Use :func:`complete_blocks` to drop incomplete blocks in an
  explicit step, or assign a value before calling.

References
----------
- Friedman, M. (1937). The use of ranks to avoid the assumption of normality
  implicit in the analysis of variance. Journal of the American Statistical
  Association, 32(200), 675-701.
- Wilcoxon, F. (1945). Individual comparisons by ranking methods. Biometrics
  Bulletin, 1(6), 80-83.
- Holm, S. (1979). A simple sequentially rejective multiple test procedure.
  Scandinavian Journal of Statistics, 6(2), 65-70.
- Hodges, J. L., Jr., & Lehmann, E. L. (1963). Estimates of location based on
  rank tests. Annals of Mathematical Statistics, 34(2), 598-611.
- Clopper, C. J., & Pearson, E. S. (1934). The use of confidence or fiducial
  limits illustrated in the case of the binomial. Biometrika, 26(4), 404-413.
- Schuirmann, D. J. (1987). A comparison of the two one-sided tests procedure
  and the power approach for assessing the equivalence of average
  bioavailability. Journal of Pharmacokinetics and Biopharmaceutics, 15(6),
  657-680. (Two one-sided tests, stated there with t tests.)
- Hollander, M., Wolfe, D. A., & Chicken, E. (2014). Nonparametric Statistical
  Methods (3rd ed.). Wiley. (Tie corrections and the exact interval of the
  Hodges-Lehmann estimator.)
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from itertools import permutations

__all__ = [
    "BinomialInterval",
    "EquivalenceResult",
    "FriedmanResult",
    "HodgesLehmannResult",
    "HolmResult",
    "WilcoxonResult",
    "clopper_pearson",
    "complete_blocks",
    "equivalence_test",
    "friedman",
    "hodges_lehmann",
    "holm",
    "paired_differences",
    "wilcoxon_signed_rank",
]

# Largest number of blocks for which ``friedman(method="auto")`` computes the
# exact p-value, for each number of treatments. Ties inside the blocks make the
# count slower (a few ties mixed with untied blocks were the slowest pattern found), so
# tables with ties have their own limits.
#
# The limits keep the slowest table found at about 4 s. Times at the limit,
# measured on one development machine (other machines differ):
#   3 treatments: 0.01 s without ties, 0.04 s with ties.
#   4 treatments: 0.3 s without ties, 2.0 s with ties.
#   5 treatments: 3.5 s without ties (12 blocks), 3.9 s with ties (8 blocks).
# For 5 treatments with ties the time grows to about 9 s at 9 blocks, 15 s at
# 10 and 40 s at 12.
_FRIEDMAN_EXACT_MAX_BLOCKS_UNTIED = {2: 30, 3: 30, 4: 20, 5: 12}
_FRIEDMAN_EXACT_MAX_BLOCKS_TIED = {2: 30, 3: 30, 4: 20, 5: 8}

# Largest number of non-zero differences for which
# ``wilcoxon_signed_rank(method="auto")`` computes the exact p-value.
_WILCOXON_EXACT_MAX_N = 50


@dataclass(frozen=True)
class FriedmanResult:
    """Outcome of :func:`friedman`."""

    statistic: float  # chi-square statistic, corrected for ties
    p_value: float
    method: str  # "exact" or "chi2"
    n: int  # blocks
    k: int  # treatments
    df: int  # k - 1
    rank_sums: tuple[float, ...]  # one for each treatment
    has_ties: bool


@dataclass(frozen=True)
class WilcoxonResult:
    """Outcome of :func:`wilcoxon_signed_rank`."""

    statistic: float  # same as w_plus
    w_plus: float  # sum of the ranks of the positive differences
    w_minus: float  # sum of the ranks of the negative differences
    p_value: float  # two-sided
    method: str  # "exact" or "normal"
    n: int  # differences given
    n_zero: int  # differences equal to zero, dropped
    n_used: int  # n - n_zero
    has_ties: bool  # ties in absolute value among the non-zero differences


@dataclass(frozen=True)
class HolmResult:
    """Outcome of :func:`holm`. `adjusted` and `reject` follow the input order."""

    adjusted: tuple[float, ...]
    reject: tuple[bool, ...]
    alpha: float
    m: int


@dataclass(frozen=True)
class HodgesLehmannResult:
    """Outcome of :func:`hodges_lehmann`."""

    estimate: float
    ci_low: float | None  # None when the confidence is not attainable
    ci_high: float | None
    confidence: float  # requested
    confidence_achieved: float | None  # exact level of the interval returned
    attainable: bool
    n: int
    method: str  # "exact"


@dataclass(frozen=True)
class BinomialInterval:
    """Outcome of :func:`clopper_pearson`."""

    low: float
    high: float
    confidence: float
    side: str  # "two-sided", "lower" or "upper"
    successes: int
    trials: int
    method: str  # "clopper-pearson"


@dataclass(frozen=True)
class EquivalenceResult:
    """Outcome of :func:`equivalence_test`."""

    equivalent: bool | None  # None when the confidence is not attainable
    attainable: bool
    estimate: float
    ci_low: float | None
    ci_high: float | None
    confidence: float  # requested, 1 - 2 * alpha
    confidence_achieved: float | None
    margin: float
    alpha: float
    n: int
    method: str  # "hodges-lehmann exact interval"


# ---------------------------------------------------------------------------
# Input handling
# ---------------------------------------------------------------------------


def _floats(values: Sequence[float], name: str) -> list[float]:
    if isinstance(values, (str, bytes)):
        raise ValueError(f"{name} must be a sequence of numbers")
    out = []
    for value in values:
        try:
            number = float(value)
        except TypeError, ValueError:
            raise ValueError(f"{name} must contain only numbers, got {value!r}") from None
        if not math.isfinite(number):
            raise ValueError(f"{name} must contain only finite numbers, got {value!r}")
        out.append(number)
    return out


def _quantize(values: list[float], decimals: int | None) -> list[float]:
    if decimals is None:
        return values
    if isinstance(decimals, bool) or not isinstance(decimals, int):
        raise ValueError("decimals must be an int or None")
    # Adding 0.0 turns -0.0 into 0.0.
    return [round(v, decimals) + 0.0 for v in values]


def _doubled_midranks(values: Sequence[float]) -> tuple[list[int], int]:
    """Average ranks times two, and the tie term sum(t^3 - t).

    Doubling keeps the ranks integer when values tie (a midrank can end in .5),
    so the exact p-values count with integers only.
    """
    n = len(values)
    order = sorted(range(n), key=values.__getitem__)
    ranks = [0] * n
    tie_term = 0
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        size = j - i + 1
        tie_term += size**3 - size
        for position in range(i, j + 1):
            ranks[order[position]] = i + j + 2  # (first rank + last rank) of the group
        i = j + 1
    return ranks, tie_term


def _check_method(method: str, allowed: tuple[str, ...]) -> None:
    if method not in allowed:
        raise ValueError(f"method must be one of {', '.join(allowed)}")


def _check_probability(value: float, name: str, upper: float = 1.0) -> None:
    if not (isinstance(value, (int, float)) and 0.0 < value < upper):
        raise ValueError(f"{name} must be between 0 and {upper:g}, both excluded")


def complete_blocks(
    blocks: Sequence[Sequence[float | None]],
) -> tuple[tuple[tuple[float, ...], ...], tuple[int, ...]]:
    """Split a table into its complete blocks and the indices of the rest.

    A block is complete when every value is a finite number. Returns
    ``(kept, dropped)``: the complete blocks in their order, and the positions
    in ``blocks`` of the ones left out, so the caller can report them. The
    tests do not call this by themselves: dropping a block is the caller's
    decision.
    """
    kept = []
    dropped = []
    for index, block in enumerate(blocks):
        if isinstance(block, (str, bytes)):
            raise ValueError(f"block {index} must be a sequence of numbers")
        values = tuple(block)
        if all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            for v in values
        ):
            kept.append(tuple(float(v) for v in values))
        else:
            dropped.append(index)
    return tuple(kept), tuple(dropped)


def paired_differences(x: Sequence[float], y: Sequence[float]) -> tuple[float, ...]:
    """``y - x`` for each block, for two treatments measured in the same blocks."""
    a = _floats(x, "x")
    b = _floats(y, "y")
    if len(a) != len(b):
        raise ValueError("x and y must have the same length")
    if not a:
        raise ValueError("x and y must not be empty")
    return tuple(q - p for p, q in zip(a, b, strict=True))


def _differences(differences: Sequence[float], decimals: int | None) -> list[float]:
    values = _quantize(_floats(differences, "differences"), decimals)
    if not values:
        raise ValueError("differences must not be empty")
    return values


# ---------------------------------------------------------------------------
# Friedman test
# ---------------------------------------------------------------------------


def _chi2_sf(x: float, df: int) -> float:
    """Upper tail of the chi-square distribution for integer ``df``.

    Closed form: a finite sum times ``exp(-x/2)``, plus ``erfc`` when ``df`` is
    odd. All the terms are positive, so there is no cancellation.
    """
    if x <= 0.0:
        return 1.0
    half = x / 2.0
    if df % 2 == 0:
        term = 1.0
        total = 1.0
        for j in range(1, df // 2):
            term *= half / j
            total += term
        return math.exp(-half) * total
    term = math.sqrt(2.0 * x / math.pi)
    total = 0.0
    for j in range(1, (df - 1) // 2 + 1):
        if j > 1:
            term *= x / (2 * j - 1)
        total += term
    return math.erfc(math.sqrt(half)) + math.exp(-half) * total


def _friedman_exact_p(rank_blocks: list[list[int]], observed: int) -> float:
    """P(sum of squared rank sums >= observed) over all orders inside the blocks.

    The statistic depends on the rank sums only through their sum of squares,
    and it does not change when the treatments are relabelled. So the count
    runs block by block over the sorted vector of rank sums, which is far
    smaller than the (k!)^n orderings.
    """
    k = len(rank_blocks[0])
    state: dict[tuple[int, ...], int] = {(0,) * k: 1}
    orders_of: dict[tuple[int, ...], tuple[tuple[tuple[int, ...], int], ...]] = {}
    for ranks in rank_blocks:
        key = tuple(sorted(ranks))
        orders = orders_of.get(key)
        if orders is None:
            orders = orders_of[key] = tuple(Counter(permutations(key)).items())
        new: dict[tuple[int, ...], int] = {}
        for sums, count in state.items():
            for order, multiplicity in orders:
                merged = tuple(sorted([a + b for a, b in zip(sums, order, strict=True)]))
                new[merged] = new.get(merged, 0) + count * multiplicity
        state = new
    hits = sum(count for sums, count in state.items() if sum(s * s for s in sums) >= observed)
    return hits / math.factorial(k) ** len(rank_blocks)


def friedman(
    blocks: Sequence[Sequence[float]], *, decimals: int | None, method: str = "auto"
) -> FriedmanResult:
    r"""Friedman test over ``n`` blocks by ``k`` treatments.

    Values are ranked inside each block, with average ranks for ties. With
    rank sums $R_j$ and tie groups of sizes $t$:

    $$Q = \frac{12 \sum_j R_j^2 - 3 n^2 k (k+1)^2}
               {n k (k+1) - \frac{1}{k-1} \sum (t^3 - t)}.$$

    ``method``:

    - ``"exact"``: the p-value is the share of all the orderings inside the
      blocks (each block keeps its own ties) with a statistic at least as
      large as the observed one.
    - ``"chi2"``: chi-square approximation with ``k - 1`` degrees of freedom.
    - ``"auto"``: exact for small tables, chi-square for the rest. The result
      says which one was used. The exact p-value is used up to 30 blocks for 2
      or 3 treatments and 20 blocks for 4. For 5 treatments it is used up to
      12 blocks when no block has ties and up to 8 blocks when any block has
      them, because ties make the count much slower. With 6 or more
      treatments it is always chi-square.

    The limits of ``"auto"`` only bound the waiting time. For a final analysis
    ask for ``method="exact"``, which has no limit on the table size. Its time
    and memory grow fast with the number of treatments and of blocks. With 5
    treatments and 12 blocks expect a few seconds without ties and up to about
    a minute with ties. For 6 or more treatments the cost was not measured.

    If every block is fully tied the statistic is 0 and the p-value is 1.
    Two treatments are allowed (the test is then a sign test).
    """
    _check_method(method, ("auto", "exact", "chi2"))
    if isinstance(blocks, (str, bytes)):
        raise ValueError("blocks must be a sequence of blocks")
    rows = []
    for index, block in enumerate(blocks):
        if isinstance(block, (int, float)) or block is None:
            raise ValueError(f"block {index} must be a sequence of numbers")
        rows.append(_quantize(_floats(block, f"block {index}"), decimals))
    if not rows:
        raise ValueError("blocks must not be empty")
    n = len(rows)
    k = len(rows[0])
    if k < 2:
        raise ValueError("each block needs at least two treatments")
    for index, row in enumerate(rows):
        if len(row) != k:
            raise ValueError(f"block {index} has {len(row)} values, expected {k}")

    rank_blocks = []
    tie_term = 0
    for row in rows:
        ranks, ties = _doubled_midranks(row)
        rank_blocks.append(ranks)
        tie_term += ties
    doubled_sums = [sum(ranks[j] for ranks in rank_blocks) for j in range(k)]
    observed = sum(s * s for s in doubled_sums)

    # Same formula as the docstring, in integers: the doubled sums give
    # 12 * sum(R^2) = 3 * sum((2R)^2), and both sides are multiplied by k - 1.
    numerator = (3 * observed - 3 * n * n * k * (k + 1) ** 2) * (k - 1)
    denominator = n * k * (k * k - 1) - tie_term
    statistic = numerator / denominator if denominator else 0.0

    if method == "auto":
        limits = _FRIEDMAN_EXACT_MAX_BLOCKS_TIED if tie_term else _FRIEDMAN_EXACT_MAX_BLOCKS_UNTIED
        exact = n <= limits.get(k, 0)
    else:
        exact = method == "exact"
    if denominator == 0:
        p_value = 1.0
    elif exact:
        p_value = _friedman_exact_p(rank_blocks, observed)
    else:
        p_value = _chi2_sf(statistic, k - 1)
    return FriedmanResult(
        statistic=statistic,
        p_value=p_value,
        method="exact" if exact else "chi2",
        n=n,
        k=k,
        df=k - 1,
        rank_sums=tuple(s / 2 for s in doubled_sums),
        has_ties=tie_term > 0,
    )


# ---------------------------------------------------------------------------
# Wilcoxon signed-rank test
# ---------------------------------------------------------------------------


def _subset_sum_counts(weights: Sequence[int]) -> list[int]:
    """``counts[s]``: how many subsets of ``weights`` add up to ``s``.

    With the ranks as weights this is the null distribution of the sum of
    positive ranks: every assignment of signs is one subset. It gives the same
    counts as listing the 2^n assignments, in time n times the total.
    """
    total = sum(weights)
    counts = [0] * (total + 1)
    counts[0] = 1
    reach = 0
    for weight in weights:
        reach += weight
        for s in range(reach, weight - 1, -1):
            counts[s] += counts[s - weight]
    return counts


def wilcoxon_signed_rank(
    differences: Sequence[float], *, decimals: int | None, method: str = "auto"
) -> WilcoxonResult:
    """Two-sided Wilcoxon signed-rank test for paired differences.

    Zeros and ties, decided after rounding to ``decimals``:

    - Differences equal to zero are dropped and ``n`` goes down with them, as
      in Wilcoxon's original procedure. ``n_zero`` and ``n_used`` report it.
    - Differences that tie in absolute value share the average of their ranks.

    ``method``:

    - ``"exact"``: every assignment of signs to the observed ranks is equally
      likely under the null hypothesis. The p-value is twice the smaller tail
      of that distribution, at most 1. With ties it is the distribution of the
      observed average ranks, not the table for untied data.
    - ``"normal"``: normal approximation with the tie correction of the
      variance and no continuity correction.
    - ``"auto"``: exact up to 50 non-zero differences, normal above.

    If every difference is zero there is nothing to test: the p-value is 1 and
    ``n_used`` is 0.
    """
    _check_method(method, ("auto", "exact", "normal"))
    values = _differences(differences, decimals)
    nonzero = [v for v in values if v != 0.0]
    n = len(values)
    n_used = len(nonzero)
    exact = n_used <= _WILCOXON_EXACT_MAX_N if method == "auto" else method == "exact"

    ranks, tie_term = _doubled_midranks([abs(v) for v in nonzero])
    doubled_plus = sum(r for r, v in zip(ranks, nonzero, strict=True) if v > 0.0)
    doubled_total = n_used * (n_used + 1)

    if n_used == 0:
        p_value = 1.0
    elif exact:
        counts = _subset_sum_counts(ranks)
        lower = sum(counts[: doubled_plus + 1])
        upper = sum(counts[doubled_plus:])
        p_value = min(1.0, 2 * min(lower, upper) / 2**n_used)
    else:
        mean = doubled_total / 4
        variance = n_used * (n_used + 1) * (2 * n_used + 1) / 24 - tie_term / 48
        z = (doubled_plus / 2 - mean) / math.sqrt(variance)
        p_value = math.erfc(abs(z) / math.sqrt(2.0))
    return WilcoxonResult(
        statistic=doubled_plus / 2,
        w_plus=doubled_plus / 2,
        w_minus=(doubled_total - doubled_plus) / 2,
        p_value=p_value,
        method="exact" if exact else "normal",
        n=n,
        n_zero=n - n_used,
        n_used=n_used,
        has_ties=tie_term > 0,
    )


# ---------------------------------------------------------------------------
# Holm correction
# ---------------------------------------------------------------------------


def holm(p_values: Sequence[float], *, alpha: float = 0.05) -> HolmResult:
    """Holm step-down correction for ``m`` comparisons.

    The i-th smallest p-value (from 1) is compared with ``alpha / (m - i + 1)``,
    and the procedure stops at the first one that is not rejected. The adjusted
    p-value is ``(m - i + 1) * p``, made non-decreasing along the sorted order
    and capped at 1, so ``adjusted <= alpha`` gives the same decisions.
    """
    values = _floats(p_values, "p_values")
    if not values:
        raise ValueError("p_values must not be empty")
    if any(p < 0.0 or p > 1.0 for p in values):
        raise ValueError("p_values must be between 0 and 1")
    _check_probability(alpha, "alpha")
    m = len(values)
    adjusted = [0.0] * m
    running = 0.0
    for position, index in enumerate(sorted(range(m), key=values.__getitem__)):
        running = max(running, min(1.0, (m - position) * values[index]))
        adjusted[index] = running
    return HolmResult(
        adjusted=tuple(adjusted),
        reject=tuple(p <= alpha for p in adjusted),
        alpha=alpha,
        m=m,
    )


# ---------------------------------------------------------------------------
# Hodges-Lehmann estimator and equivalence
# ---------------------------------------------------------------------------


def _walsh_averages(values: list[float], decimals: int | None) -> list[float]:
    n = len(values)
    averages = sorted((values[i] + values[j]) / 2 for i in range(n) for j in range(i, n))
    # A half sum of values with d decimals has at most d + 1. Without this an average
    # equal to the equivalence margin can land one bit inside it.
    if decimals is not None:
        averages = [round(a, decimals + 1) for a in averages]
    return averages


def _median_of_sorted(values: list[float]) -> float:
    middle = len(values) // 2
    if len(values) % 2:
        return values[middle]
    return (values[middle - 1] + values[middle]) / 2


def _walsh_interval(
    walsh: list[float], n: int, tail: float
) -> tuple[float, float, float] | tuple[None, None, None]:
    """Exact interval with at most ``tail`` probability outside on each side.

    Returns ``(low, high, confidence_achieved)``, or three ``None`` when even
    the widest interval (smallest to largest Walsh average) leaves more than
    ``tail`` on each side.
    """
    counts = _subset_sum_counts(range(1, n + 1))
    # Exact comparison: the count over 2^n against the float's own value.
    limit = Fraction(tail) * 2**n
    depth = 0  # how many Walsh averages are cut from each end, plus one
    below = 0  # count of sign assignments with T+ <= depth - 1
    while depth < len(counts) and below + counts[depth] <= limit:
        below += counts[depth]
        depth += 1
    if depth == 0:
        return None, None, None
    return walsh[depth - 1], walsh[len(walsh) - depth], 1.0 - 2 * below / 2**n


def hodges_lehmann(
    differences: Sequence[float], *, decimals: int | None, confidence: float = 0.95
) -> HodgesLehmannResult:
    """Hodges-Lehmann estimate of the paired difference, with its exact interval.

    The estimate is the median of the Walsh averages ``(d_i + d_j) / 2`` for
    ``i <= j``. All the differences count, zeros included.

    The interval runs between two order statistics of the Walsh averages,
    chosen from the exact null distribution of the signed-rank statistic for
    untied data. That distribution is discrete, so the level actually reached
    (``confidence_achieved``) is at least the one requested, never below it.
    When ``n`` is too small for the requested confidence (95 % needs ``n >=
    6``), ``attainable`` is False and the bounds are None: no approximate
    interval is returned in their place. With ties among the differences the
    interval is no longer exactly distribution-free.
    """
    _check_probability(confidence, "confidence")
    values = _differences(differences, decimals)
    walsh = _walsh_averages(values, decimals)
    low, high, achieved = _walsh_interval(walsh, len(values), (1.0 - confidence) / 2)
    return HodgesLehmannResult(
        estimate=_median_of_sorted(walsh),
        ci_low=low,
        ci_high=high,
        confidence=confidence,
        confidence_achieved=achieved,
        attainable=low is not None,
        n=len(values),
        method="exact",
    )


def equivalence_test(
    differences: Sequence[float],
    *,
    margin: float,
    decimals: int | None,
    alpha: float = 0.05,
) -> EquivalenceResult:
    """Equivalence of two paired treatments within ``±margin``.

    Equivalence is declared when the exact ``1 - 2 * alpha`` confidence
    interval of the Hodges-Lehmann difference lies strictly inside
    ``(-margin, margin)``. This is the interval form of two one-sided tests at
    level ``alpha`` each (Schuirmann, 1987). Schuirmann states the procedure
    with t tests; here the two tests are Wilcoxon signed-rank tests, through
    the distribution-free interval that matches them.

    When ``n`` is too small for an exact interval at that confidence (alpha =
    0.05 needs ``n >= 5``), ``attainable`` is False and ``equivalent`` is None:
    the question cannot be answered with this ``n``, and no approximation is
    used in its place.
    """
    if not (isinstance(margin, (int, float)) and math.isfinite(margin) and margin > 0):
        raise ValueError("margin must be a finite number > 0")
    _check_probability(alpha, "alpha", upper=0.5)
    values = _differences(differences, decimals)
    walsh = _walsh_averages(values, decimals)
    low, high, achieved = _walsh_interval(walsh, len(values), alpha)
    attainable = low is not None
    return EquivalenceResult(
        equivalent=(-margin < low and high < margin) if attainable else None,
        attainable=attainable,
        estimate=_median_of_sorted(walsh),
        ci_low=low,
        ci_high=high,
        confidence=1.0 - 2 * alpha,
        confidence_achieved=achieved,
        margin=float(margin),
        alpha=alpha,
        n=len(values),
        method="hodges-lehmann exact interval",
    )


# ---------------------------------------------------------------------------
# Clopper-Pearson interval
# ---------------------------------------------------------------------------


def _binomial_tail(first: int, last: int, trials: int, p: float) -> float:
    """P(first <= X <= last) for X binomial(trials, p), with 0 < p < 1."""
    log_p = math.log(p)
    log_q = math.log1p(-p)
    log_n = math.lgamma(trials + 1)
    return math.fsum(
        math.exp(
            log_n
            - math.lgamma(i + 1)
            - math.lgamma(trials - i + 1)
            + i * log_p
            + (trials - i) * log_q
        )
        for i in range(first, last + 1)
    )


def _solve_increasing(function, target: float) -> float:
    """Root of ``function(p) = target`` on (0, 1) by bisection; function rises with p."""
    low, high = 0.0, 1.0
    while True:
        middle = (low + high) / 2
        if middle <= low or middle >= high:
            return middle
        if function(middle) < target:
            low = middle
        else:
            high = middle


def clopper_pearson(
    successes: int, trials: int, *, confidence: float = 0.95, side: str = "two-sided"
) -> BinomialInterval:
    """Exact (Clopper-Pearson) confidence interval for a binomial proportion.

    ``side``:

    - ``"two-sided"``: ``(1 - confidence) / 2`` on each side.
    - ``"lower"``: one-sided lower bound; ``high`` is 1.
    - ``"upper"``: one-sided upper bound; ``low`` is 0.

    The bounds solve the binomial tail equations by bisection. With all
    successes the one-sided lower bound is ``(1 - confidence) ** (1 / trials)``.
    """
    for value, name in ((successes, "successes"), (trials, "trials")):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be an int")
    if trials < 1:
        raise ValueError("trials must be >= 1")
    if not 0 <= successes <= trials:
        raise ValueError("successes must be between 0 and trials")
    _check_probability(confidence, "confidence")
    _check_method(side, ("two-sided", "lower", "upper"))
    tail = (1.0 - confidence) / 2 if side == "two-sided" else 1.0 - confidence

    low = 0.0
    if side != "upper" and successes > 0:
        if successes == trials:
            low = tail ** (1.0 / trials)
        else:
            # P(X >= successes) rises with p; the bound is where it equals `tail`.
            low = _solve_increasing(lambda p: _binomial_tail(successes, trials, trials, p), tail)
    high = 1.0
    if side != "lower" and successes < trials:
        if successes == 0:
            high = 1.0 - tail ** (1.0 / trials)
        else:
            # P(X <= successes) falls with p, so its complement rises.
            high = _solve_increasing(
                lambda p: 1.0 - _binomial_tail(0, successes, trials, p), 1.0 - tail
            )
    return BinomialInterval(
        low=low,
        high=high,
        confidence=confidence,
        side=side,
        successes=successes,
        trials=trials,
        method="clopper-pearson",
    )
