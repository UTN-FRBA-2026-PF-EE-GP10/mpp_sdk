"""Unit tests for the paired non-parametric tests."""

import itertools
import math
import random

import pytest

from mpp_sdk import nonparametric as npm

# Worked example with invented numbers (they only illustrate the arithmetic,
# they are not measurements). Steady-state efficiency in percent, one row for
# each block: P&O, Scan&Track, PSO.
EXAMPLE = [
    [99.1, 99.6, 99.4],
    [98.8, 99.5, 99.0],
    [99.0, 99.7, 99.5],
]
SCAN_MINUS_PO = npm.paired_differences([r[0] for r in EXAMPLE], [r[1] for r in EXAMPLE])


# ---------------------------------------------------------------------------
# Independent brute-force references
# ---------------------------------------------------------------------------


def _friedman_brute_p(blocks, decimals):
    """Exact p-value by listing every ordering inside every block."""
    observed = npm.friedman(blocks, decimals=decimals, method="chi2").statistic
    hits = total = 0
    for table in itertools.product(*(itertools.permutations(b) for b in blocks)):
        total += 1
        if npm.friedman(table, decimals=decimals, method="chi2").statistic >= observed - 1e-9:
            hits += 1
    return hits / total


def _midranks(values):
    ordered = sorted(values)
    return [ordered.index(v) + 1 + (ordered.count(v) - 1) / 2 for v in values]


def _wilcoxon_brute_p(differences):
    """Exact two-sided p-value by listing the 2^n assignments of signs."""
    nonzero = [d for d in differences if d != 0]
    ranks = _midranks([abs(d) for d in nonzero])
    w_plus = sum(r for r, d in zip(ranks, nonzero, strict=True) if d > 0)
    lower = upper = 0
    for signs in itertools.product((0, 1), repeat=len(ranks)):
        w = sum(r for r, s in zip(ranks, signs, strict=True) if s)
        lower += w <= w_plus
        upper += w >= w_plus
    return min(1.0, 2 * min(lower, upper) / 2 ** len(ranks))


# ---------------------------------------------------------------------------
# Friedman
# ---------------------------------------------------------------------------


def test_friedman_worked_example():
    exact = npm.friedman(EXAMPLE, decimals=1)
    assert exact.rank_sums == (3.0, 9.0, 6.0)
    assert exact.statistic == pytest.approx(6.0)
    assert exact.method == "exact"
    assert exact.p_value == pytest.approx(1 / 36)
    assert (exact.n, exact.k, exact.df) == (3, 3, 2)
    assert not exact.has_ties

    approx = npm.friedman(EXAMPLE, decimals=1, method="chi2")
    assert approx.method == "chi2"
    assert approx.statistic == pytest.approx(6.0)
    assert approx.p_value == pytest.approx(math.exp(-3))


@pytest.mark.parametrize(
    "blocks",
    [
        EXAMPLE,
        [[1, 2, 3], [2, 1, 3], [1, 3, 2], [1, 2, 3]],
        [[1, 2, 3, 4], [1, 3, 2, 4], [2, 1, 4, 3]],
        [[1, 1, 2], [1, 2, 3], [1, 2, 3]],
        [[1, 1, 2, 2], [1, 2, 3, 3], [4, 3, 2, 1]],
        [[5, 5, 5], [1, 2, 3], [1, 2, 2], [3, 1, 2]],
    ],
)
def test_friedman_exact_matches_brute_force(blocks):
    got = npm.friedman(blocks, decimals=1, method="exact")
    assert got.p_value == pytest.approx(_friedman_brute_p(blocks, 1), abs=1e-12)


def test_friedman_ties_inside_a_block():
    # Ranks (1.5, 1.5, 3), (1, 2, 3), (1, 2, 3): sums 3.5, 5.5, 9.
    # 12 * (3.5^2 + 5.5^2 + 9^2) - 3 * 9 * 3 * 16 = 1482 - 1296 = 186.
    # Denominator 3 * 3 * 4 - (2^3 - 2) / 2 = 33.
    got = npm.friedman([[1, 1, 2], [1, 2, 3], [1, 2, 3]], decimals=None)
    assert got.rank_sums == (3.5, 5.5, 9.0)
    assert got.statistic == pytest.approx(186 / 33)
    assert got.has_ties


def test_friedman_all_tied():
    got = npm.friedman([[2.0, 2.0, 2.0], [7.0, 7.0, 7.0]], decimals=None)
    assert got.statistic == 0.0
    assert got.p_value == 1.0
    assert got.rank_sums == (4.0, 4.0, 4.0)


def test_friedman_one_block_two_treatments():
    exact = npm.friedman([[1.0, 2.0]], decimals=None)
    assert (exact.n, exact.k, exact.df) == (1, 2, 1)
    assert exact.statistic == pytest.approx(1.0)
    assert exact.method == "exact"
    assert exact.p_value == 1.0
    approx = npm.friedman([[1.0, 2.0]], decimals=None, method="chi2")
    assert approx.p_value == pytest.approx(math.erfc(math.sqrt(0.5)))


def test_friedman_does_not_depend_on_block_order():
    rng = random.Random(7)
    blocks = [[round(rng.gauss(0, 1), 1) for _ in range(4)] for _ in range(9)]
    reference = npm.friedman(blocks, decimals=1)
    for _ in range(5):
        rng.shuffle(blocks)
        assert npm.friedman(blocks, decimals=1) == reference


def test_friedman_decimals_decide_the_ties():
    blocks = [[0.1 + 0.2, 0.3, 1.0], [1.0, 2.0, 3.0]]
    assert not npm.friedman(blocks, decimals=None).has_ties
    assert npm.friedman(blocks, decimals=6).has_ties


@pytest.mark.parametrize(
    "blocks",
    [
        [],
        [[]],
        [[1.0]],
        [[1.0, 2.0, 3.0], [1.0, 2.0]],
        [[1.0, 2.0], [1.0, 2.0, 3.0]],
        [[1.0, 2.0], []],
        [[1.0, float("nan")], [1.0, 2.0]],
        [[1.0, float("inf")], [1.0, 2.0]],
        [[1.0, None], [1.0, 2.0]],
        [[1.0, "x"], [1.0, 2.0]],
        [1.0, 2.0],
    ],
)
def test_friedman_rejects_bad_tables(blocks):
    with pytest.raises(ValueError):
        npm.friedman(blocks, decimals=None)


def test_friedman_error_names_the_block():
    with pytest.raises(ValueError, match="block 1 has 2 values, expected 3"):
        npm.friedman([[1.0, 2.0, 3.0], [1.0, 2.0]], decimals=None)
    with pytest.raises(ValueError, match="block 1"):
        npm.friedman([[1.0, 2.0], [1.0, None]], decimals=None)


def test_friedman_method_selection():
    def table(n, k):
        return [list(range(k)) for _ in range(n)]

    assert npm.friedman(table(30, 3), decimals=None).method == "exact"
    assert npm.friedman(table(31, 3), decimals=None).method == "chi2"
    assert npm.friedman(table(20, 4), decimals=None).method == "exact"
    assert npm.friedman(table(21, 4), decimals=None).method == "chi2"
    assert npm.friedman(table(13, 5), decimals=None).method == "chi2"
    assert npm.friedman(table(3, 6), decimals=None).method == "chi2"
    assert npm.friedman(table(2, 6), decimals=None, method="exact").method == "exact"
    with pytest.raises(ValueError):
        npm.friedman(table(3, 3), decimals=None, method="f")


def test_friedman_auto_limit_depends_on_ties(monkeypatch):
    # Only the choice of method is under test. The exact count is replaced,
    # because at 5 treatments and 12 blocks it takes seconds.
    monkeypatch.setattr(npm, "_friedman_exact_p", lambda rank_blocks, observed: 0.5)

    def chosen(n, k, tied_blocks):
        untied = list(range(k))
        tied = [0, *range(k - 1)]  # the first two values tie
        table = [tied] * tied_blocks + [untied] * (n - tied_blocks)
        result = npm.friedman(table, decimals=None)
        assert result.has_ties == (tied_blocks > 0)
        return result.method

    # (treatments, largest exact n without ties, largest exact n with ties)
    for k, untied_limit, tied_limit in ((2, 30, 30), (3, 30, 30), (4, 20, 20), (5, 12, 8)):
        assert chosen(untied_limit, k, 0) == "exact"
        assert chosen(untied_limit + 1, k, 0) == "chi2"
        assert chosen(tied_limit, k, tied_limit) == "exact"
        assert chosen(tied_limit + 1, k, tied_limit + 1) == "chi2"

    # One block with a tie is enough to move a table to the limit with ties.
    assert chosen(10, 5, 0) == "exact"
    assert chosen(10, 5, 1) == "chi2"
    assert chosen(8, 5, 1) == "exact"
    # Six or more treatments never use the exact p-value by themselves.
    assert chosen(2, 6, 0) == "chi2"
    assert chosen(2, 6, 1) == "chi2"
    # An explicit request has no limit.
    assert npm.friedman([list(range(5))] * 13, decimals=None, method="exact").method == "exact"


def test_friedman_full_agreement_exact_p():
    # n blocks in the same order: only the k! relabellings reach the maximum,
    # out of (k!)^n orderings.
    for n, k in ((4, 3), (3, 4), (6, 5)):
        got = npm.friedman([list(range(k))] * n, decimals=None, method="exact")
        assert got.p_value == pytest.approx(math.factorial(k) ** (1 - n))
        assert got.statistic == pytest.approx(n * (k - 1))


# ---------------------------------------------------------------------------
# Wilcoxon signed-rank
# ---------------------------------------------------------------------------


def test_wilcoxon_worked_example():
    differences = list(SCAN_MINUS_PO)
    assert differences == pytest.approx([0.5, 0.7, 0.7])
    got = npm.wilcoxon_signed_rank(SCAN_MINUS_PO, decimals=1)
    assert got.w_plus == 6.0
    assert got.w_minus == 0.0
    assert got.statistic == got.w_plus
    assert got.method == "exact"
    assert got.p_value == pytest.approx(0.25)
    assert (got.n, got.n_zero, got.n_used) == (3, 0, 3)
    assert got.has_ties


@pytest.mark.parametrize("n", [6, 8, 9, 10, 11])
def test_wilcoxon_same_sign_gives_smallest_p(n):
    differences = [0.1 * (i + 1) for i in range(n)]
    assert npm.wilcoxon_signed_rank(differences, decimals=6).p_value == pytest.approx(2 / 2**n)
    negated = [-d for d in differences]
    assert npm.wilcoxon_signed_rank(negated, decimals=6).p_value == pytest.approx(2 / 2**n)


def test_wilcoxon_zeros_and_ties():
    differences = [0.0, 0.5, -0.2, 0.7, 0.7, 1.1, -0.3, 0.9]
    got = npm.wilcoxon_signed_rank(differences, decimals=1)
    assert (got.n, got.n_zero, got.n_used) == (8, 1, 7)
    assert got.has_ties
    # |d| ranks: 0.2 -> 1, 0.3 -> 2, 0.5 -> 3, 0.7 and 0.7 -> 4.5, 0.9 -> 6, 1.1 -> 7.
    assert got.w_minus == 3.0
    assert got.w_plus == 25.0
    assert got.p_value == pytest.approx(_wilcoxon_brute_p(differences), abs=1e-15)


def test_wilcoxon_exact_matches_brute_force():
    rng = random.Random(11)
    for n in (1, 2, 5, 9, 12):
        for _ in range(5):
            differences = [round(rng.gauss(0.2, 1), 1) for _ in range(n)]
            got = npm.wilcoxon_signed_rank(differences, decimals=1, method="exact")
            assert got.p_value == pytest.approx(_wilcoxon_brute_p(differences), abs=1e-15)


def test_wilcoxon_all_zero():
    got = npm.wilcoxon_signed_rank([0.0, 0.0, 0.0], decimals=None)
    assert got.p_value == 1.0
    assert (got.n, got.n_zero, got.n_used) == (3, 3, 0)
    assert got.w_plus == 0.0 and got.w_minus == 0.0


def test_wilcoxon_one_difference():
    got = npm.wilcoxon_signed_rank([0.4], decimals=None)
    assert got.p_value == 1.0
    assert got.w_plus == 1.0


def test_wilcoxon_decimals_decide_ties_and_zeros():
    tied = [0.1 + 0.2, 0.3, -0.5]
    assert not npm.wilcoxon_signed_rank(tied, decimals=None).has_ties
    assert npm.wilcoxon_signed_rank(tied, decimals=6).has_ties

    almost_zero = [0.1 + 0.2 - 0.3, 1.0, 2.0]
    assert npm.wilcoxon_signed_rank(almost_zero, decimals=None).n_zero == 0
    assert npm.wilcoxon_signed_rank(almost_zero, decimals=6).n_zero == 1
    # A value that rounds to -0.0 is a zero too.
    assert npm.wilcoxon_signed_rank([-0.04, 1.0], decimals=1).n_zero == 1


def test_wilcoxon_does_not_depend_on_order():
    rng = random.Random(3)
    differences = [round(rng.gauss(0.3, 1), 1) for _ in range(12)]
    reference = npm.wilcoxon_signed_rank(differences, decimals=1)
    for _ in range(5):
        rng.shuffle(differences)
        assert npm.wilcoxon_signed_rank(differences, decimals=1) == reference


def test_wilcoxon_method_selection():
    rng = random.Random(5)
    fifty = [rng.gauss(0.1, 1) for _ in range(50)]
    assert npm.wilcoxon_signed_rank(fifty, decimals=None).method == "exact"
    more = fifty + [0.123]
    normal = npm.wilcoxon_signed_rank(more, decimals=None)
    assert normal.method == "normal"
    # Tolerance: the sum of two bounds on the two-sided p-value, for n = 51.
    # No continuity correction: 2 * phi(0) * 0.5 / sd = 0.003739 (sd = 106.684).
    # Lighter tails than the normal: 2 * (0.0699 / 24) * 0.5506 = 0.003207, from
    # the null excess kurtosis (-0.0699) and the largest |z^3 - 3z| * phi(z).
    exact = npm.wilcoxon_signed_rank(more, decimals=None, method="exact")
    assert normal.p_value == pytest.approx(exact.p_value, abs=0.007)
    # Zeros do not count towards the limit.
    assert npm.wilcoxon_signed_rank(fifty + [0.0] * 10, decimals=None).method == "exact"
    with pytest.raises(ValueError):
        npm.wilcoxon_signed_rank(fifty, decimals=None, method="t")


@pytest.mark.parametrize("bad", [[], [1.0, float("nan")], [1.0, None], "abc"])
def test_wilcoxon_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        npm.wilcoxon_signed_rank(bad, decimals=None)


def test_decimals_must_be_int_or_none():
    with pytest.raises(ValueError):
        npm.wilcoxon_signed_rank([1.0, 2.0], decimals=1.5)
    with pytest.raises(ValueError):
        npm.friedman([[1.0, 2.0]], decimals="2")


def test_paired_differences():
    assert npm.paired_differences([1.0, 2.0], [1.5, 1.0]) == (0.5, -1.0)
    with pytest.raises(ValueError):
        npm.paired_differences([1.0, 2.0], [1.0])
    with pytest.raises(ValueError):
        npm.paired_differences([], [])
    with pytest.raises(ValueError):
        npm.paired_differences([1.0, None], [1.0, 2.0])


# ---------------------------------------------------------------------------
# Holm
# ---------------------------------------------------------------------------


def test_holm_rejects_first_only_and_stays_monotone():
    # Sorted: 0.01 * 3 = 0.03 (rejected), 0.03 * 2 = 0.06 (not rejected),
    # 0.04 * 1 = 0.04, raised to 0.06 so that the sorted order stays monotone.
    got = npm.holm([0.01, 0.04, 0.03], alpha=0.05)
    assert got.adjusted == pytest.approx((0.03, 0.06, 0.06))
    assert got.reject == (True, False, False)
    assert got.m == 3
    assert got.alpha == 0.05


def test_holm_caps_at_one():
    got = npm.holm([0.5, 0.9, 0.6])
    assert got.adjusted == (1.0, 1.0, 1.0)
    assert got.reject == (False, False, False)


def test_holm_single_value_is_unchanged():
    assert npm.holm([0.03]).adjusted == (0.03,)


def test_holm_matches_the_step_down_rule():
    rng = random.Random(13)
    for _ in range(200):
        m = rng.randint(1, 10)
        p = [rng.random() ** 4 for _ in range(m)]
        alpha = 0.05
        # Step-down: compare the i-th smallest with alpha / (m - i + 1), stop at
        # the first that fails.
        expected = [False] * m
        for i, index in enumerate(sorted(range(m), key=p.__getitem__), start=1):
            if p[index] > alpha / (m - i + 1):
                break
            expected[index] = True
        got = npm.holm(p, alpha=alpha)
        in_order = sorted(got.adjusted[i] for i in sorted(range(m), key=p.__getitem__))
        assert [got.adjusted[i] for i in sorted(range(m), key=p.__getitem__)] == in_order
        assert all(0.0 <= a <= 1.0 for a in got.adjusted)
        # The two forms can differ only when a product lands on alpha itself.
        if all(abs(a - alpha) > 1e-12 for a in got.adjusted):
            assert list(got.reject) == expected


@pytest.mark.parametrize("bad", [[], [0.5, 1.2], [-0.1], [float("nan")]])
def test_holm_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        npm.holm(bad)


def test_holm_rejects_bad_alpha():
    with pytest.raises(ValueError):
        npm.holm([0.5], alpha=0.0)
    with pytest.raises(ValueError):
        npm.holm([0.5], alpha=1.0)


# ---------------------------------------------------------------------------
# Hodges-Lehmann and equivalence
# ---------------------------------------------------------------------------

# n = 6. The 21 sorted Walsh averages are
# -0.2 -0.15 -0.1 -0.05 0 0 0.05 0.05 0.1 0.1 0.1 0.15 0.15 0.2 0.2 0.25 0.25
# 0.3 0.3 0.35 0.4, with median 0.1.
CASE_A = [0.1, -0.2, 0.3, 0.2, -0.1, 0.4]


def test_hodges_lehmann_worked_example():
    # Walsh averages 0.5 0.6 0.6 0.7 0.7 0.7: median 0.65.
    got = npm.hodges_lehmann(SCAN_MINUS_PO, decimals=1)
    assert got.estimate == pytest.approx(0.65)
    assert got.n == 3
    # 95 % is out of reach with three differences: 2 / 2^3 = 0.25 > 0.05.
    assert not got.attainable
    assert got.ci_low is None and got.ci_high is None
    assert got.confidence_achieved is None


def test_hodges_lehmann_exact_interval():
    # 90 %: P(T+ <= 2) = 3/64 <= 0.05 < P(T+ <= 3) = 5/64, so the interval is
    # the 3rd and the 19th Walsh average, at 1 - 6/64.
    got = npm.hodges_lehmann(CASE_A, decimals=1, confidence=0.90)
    assert got.estimate == pytest.approx(0.1)
    assert got.ci_low == pytest.approx(-0.1)
    assert got.ci_high == pytest.approx(0.3)
    assert got.confidence_achieved == pytest.approx(1 - 6 / 64)
    assert got.attainable
    assert got.method == "exact"

    # 95 %: P(T+ <= 0) = 1/64 <= 0.025 < P(T+ <= 1) = 2/64, so the interval is
    # the smallest and the largest Walsh average, at 1 - 2/64.
    wide = npm.hodges_lehmann(CASE_A, decimals=1)
    assert wide.ci_low == pytest.approx(-0.2)
    assert wide.ci_high == pytest.approx(0.4)
    assert wide.confidence_achieved == pytest.approx(1 - 2 / 64)


def test_hodges_lehmann_one_difference_and_zeros():
    assert npm.hodges_lehmann([0.3], decimals=None).estimate == 0.3
    # Zeros are kept: they pull the estimate towards zero.
    assert npm.hodges_lehmann([0.0, 0.0, 0.0, 1.0], decimals=None).estimate == 0.0


def test_hodges_lehmann_interval_is_dual_to_the_test():
    # A shift inside the interval is not rejected by the exact test at the
    # achieved level; a shift just outside is.
    rng = random.Random(17)
    differences = [rng.gauss(0.4, 1.0) for _ in range(10)]
    got = npm.hodges_lehmann(differences, decimals=None, confidence=0.95)
    level = 1 - got.confidence_achieved
    for shift, inside in (
        (got.ci_low + 1e-6, True),
        (got.ci_high - 1e-6, True),
        (got.ci_low - 1e-6, False),
        (got.ci_high + 1e-6, False),
    ):
        p = npm.wilcoxon_signed_rank([d - shift for d in differences], decimals=None).p_value
        assert (p > level + 1e-12) == inside


def test_hodges_lehmann_does_not_depend_on_order():
    shuffled = CASE_A[::-1]
    assert npm.hodges_lehmann(shuffled, decimals=1, confidence=0.9) == npm.hodges_lehmann(
        CASE_A, decimals=1, confidence=0.9
    )


def test_hodges_lehmann_rejects_bad_input():
    with pytest.raises(ValueError):
        npm.hodges_lehmann([], decimals=None)
    with pytest.raises(ValueError):
        npm.hodges_lehmann([1.0], decimals=None, confidence=1.0)


def test_equivalence_inside_the_margin():
    got = npm.equivalence_test(CASE_A, margin=0.5, decimals=1, alpha=0.05)
    assert got.equivalent is True
    assert got.attainable
    assert (got.ci_low, got.ci_high) == pytest.approx((-0.1, 0.3))
    assert got.estimate == pytest.approx(0.1)
    assert got.confidence == pytest.approx(0.90)
    assert got.confidence_achieved == pytest.approx(0.90625)
    assert (got.margin, got.alpha, got.n) == (0.5, 0.05, 6)


def test_equivalence_outside_the_margin():
    got = npm.equivalence_test(CASE_A, margin=0.25, decimals=1, alpha=0.05)
    assert got.equivalent is False
    assert got.attainable
    assert got.ci_high == pytest.approx(0.3)


def test_equivalence_margin_is_strict():
    # Upper bound exactly on the margin: not inside.
    exact = [0.25, -0.25, 0.5, 0.25, -0.125, 0.5]
    high = npm.equivalence_test(exact, margin=10.0, decimals=None).ci_high
    assert npm.equivalence_test(exact, margin=high, decimals=None).equivalent is False


def test_equivalence_lower_bound_on_the_margin_is_not_inside():
    # The exact bound is (-0.3 + 0.1) / 2 = -0.1, which floats put just inside.
    values = [-0.1, -0.3, 0.0, 0.0, 0.1, 0.0, 0.1, 0.1, -0.1, 0.1]
    got = npm.equivalence_test(values, margin=0.1, decimals=1)
    assert got.ci_low == -0.1
    assert got.equivalent is False


def test_equivalence_rejects_a_treatment_far_below_the_margin():
    got = npm.equivalence_test([-2.0, -2.1, -1.9, -2.2, -2.0, -1.8], margin=0.5, decimals=1)
    assert got.equivalent is False


def test_equivalence_not_attainable_with_small_n():
    # n = 4: P(T+ <= 0) = 1/16 = 0.0625 > 0.05, so no exact 90 % interval exists.
    got = npm.equivalence_test([0.1, -0.2, 0.3, 0.2], margin=0.5, decimals=1, alpha=0.05)
    assert got.equivalent is None
    assert not got.attainable
    assert got.ci_low is None and got.ci_high is None
    assert got.confidence_achieved is None
    assert got.estimate == pytest.approx(0.125)
    # n = 5 is the smallest that reaches it: 1/32 <= 0.05.
    assert npm.equivalence_test([0.1, -0.2, 0.3, 0.2, 0.0], margin=0.5, decimals=1).attainable


def test_equivalence_rejects_bad_arguments():
    with pytest.raises(ValueError):
        npm.equivalence_test(CASE_A, margin=0.0, decimals=1)
    with pytest.raises(ValueError):
        npm.equivalence_test(CASE_A, margin=float("inf"), decimals=1)
    with pytest.raises(ValueError):
        npm.equivalence_test(CASE_A, margin=0.5, decimals=1, alpha=0.5)
    with pytest.raises(ValueError):
        npm.equivalence_test([], margin=0.5, decimals=1)


# ---------------------------------------------------------------------------
# Clopper-Pearson
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("n", "expected"), [(10, 0.741), (29, 0.902)])
def test_clopper_pearson_all_successes_lower_bound(n, expected):
    got = npm.clopper_pearson(n, n, confidence=0.95, side="lower")
    assert got.low == pytest.approx(0.05 ** (1 / n))
    assert got.low == pytest.approx(expected, abs=5e-4)
    assert got.high == 1.0
    assert (got.successes, got.trials, got.side) == (n, n, "lower")
    assert got.method == "clopper-pearson"


def test_clopper_pearson_no_successes():
    got = npm.clopper_pearson(0, 10, confidence=0.95, side="upper")
    assert got.low == 0.0
    assert got.high == pytest.approx(1 - 0.05 ** (1 / 10))
    two_sided = npm.clopper_pearson(0, 10)
    assert two_sided.low == 0.0
    assert two_sided.high == pytest.approx(1 - 0.025 ** (1 / 10))


def test_clopper_pearson_bounds_solve_the_tail_equations():
    # 1 success in 2 trials: P(X >= 1) = 1 - (1 - p)^2 = 0.025 at the lower
    # bound, and by symmetry the upper bound is one minus it.
    got = npm.clopper_pearson(1, 2)
    low = 1 - math.sqrt(1 - 0.025)
    assert got.low == pytest.approx(low, abs=1e-12)
    assert got.high == pytest.approx(1 - low, abs=1e-12)


def test_clopper_pearson_one_sided_is_tighter_than_two_sided():
    one = npm.clopper_pearson(7, 10, side="lower")
    two = npm.clopper_pearson(7, 10)
    assert two.low < one.low < 0.7 < two.high
    assert one.high == 1.0


@pytest.mark.parametrize(
    ("successes", "trials"),
    [(3, 2), (-1, 5), (0, 0), (1.0, 5), (True, 5)],
)
def test_clopper_pearson_rejects_bad_counts(successes, trials):
    with pytest.raises(ValueError):
        npm.clopper_pearson(successes, trials)


def test_clopper_pearson_rejects_bad_options():
    with pytest.raises(ValueError):
        npm.clopper_pearson(1, 5, confidence=1.0)
    with pytest.raises(ValueError):
        npm.clopper_pearson(1, 5, side="both")


# ---------------------------------------------------------------------------
# Missing values
# ---------------------------------------------------------------------------


def test_complete_blocks_reports_what_it_drops():
    table = [[1.0, 2.0], [1.0, None], [3, 4], [float("nan"), 1.0], [float("inf"), 1.0]]
    kept, dropped = npm.complete_blocks(table)
    assert kept == ((1.0, 2.0), (3.0, 4.0))
    assert dropped == (1, 3, 4)
    assert npm.friedman(kept, decimals=None).n == 2
    assert npm.complete_blocks([]) == ((), ())


# ---------------------------------------------------------------------------
# Cross-checks against scipy.stats (tests only; the module does not import it)
# ---------------------------------------------------------------------------


def test_friedman_chi2_matches_scipy():
    stats = pytest.importorskip("scipy.stats")
    rng = random.Random(20261130)
    for _ in range(40):
        n = rng.randint(3, 15)
        k = rng.randint(3, 7)
        # One decimal, so that ties inside a block are common.
        blocks = [[round(rng.gauss(0, 0.3), 1) for _ in range(k)] for _ in range(n)]
        got = npm.friedman(blocks, decimals=1, method="chi2")
        if got.statistic == 0.0 and all(len(set(b)) == 1 for b in blocks):
            continue
        want = stats.friedmanchisquare(*zip(*blocks, strict=True))
        assert got.statistic == pytest.approx(float(want.statistic), rel=1e-10, abs=1e-10)
        assert got.p_value == pytest.approx(float(want.pvalue), rel=1e-9, abs=1e-14)


def test_wilcoxon_exact_matches_scipy_without_ties():
    stats = pytest.importorskip("scipy.stats")
    rng = random.Random(20261130)
    for _ in range(40):
        n = rng.randint(1, 25)
        differences = [rng.gauss(0.3, 1.0) for _ in range(n)]
        got = npm.wilcoxon_signed_rank(differences, decimals=None, method="exact")
        want = stats.wilcoxon(differences, method="exact")
        # scipy reports the smaller of the two rank sums.
        assert min(got.w_plus, got.w_minus) == pytest.approx(float(want.statistic))
        assert got.p_value == pytest.approx(float(want.pvalue), rel=1e-12)


def test_wilcoxon_normal_matches_scipy_with_ties_and_zeros():
    stats = pytest.importorskip("scipy.stats")
    rng = random.Random(20261130)
    for _ in range(20):
        n = rng.randint(20, 80)
        differences = [round(rng.gauss(0.2, 1.0), 1) for _ in range(n)]
        got = npm.wilcoxon_signed_rank(differences, decimals=1, method="normal")
        want = stats.wilcoxon(
            differences, zero_method="wilcox", correction=False, method="asymptotic"
        )
        assert got.p_value == pytest.approx(float(want.pvalue), rel=1e-9)


def test_clopper_pearson_matches_scipy():
    stats = pytest.importorskip("scipy.stats")
    rng = random.Random(20261130)
    cases = [(0, 1), (1, 1), (0, 12), (12, 12), (1, 2), (200, 400), (1999, 2000)]
    cases += [(rng.randint(0, n), n) for n in (rng.randint(1, 300) for _ in range(40))]
    for successes, trials in cases:
        for confidence in (0.90, 0.95, 0.99):
            two = npm.clopper_pearson(successes, trials, confidence=confidence)
            want = stats.binomtest(successes, trials).proportion_ci(confidence, "exact")
            assert two.low == pytest.approx(float(want.low), abs=1e-9)
            assert two.high == pytest.approx(float(want.high), abs=1e-9)

            lower = npm.clopper_pearson(successes, trials, confidence=confidence, side="lower")
            want = stats.binomtest(successes, trials, alternative="greater").proportion_ci(
                confidence, "exact"
            )
            assert lower.low == pytest.approx(float(want.low), abs=1e-9)

            upper = npm.clopper_pearson(successes, trials, confidence=confidence, side="upper")
            want = stats.binomtest(successes, trials, alternative="less").proportion_ci(
                confidence, "exact"
            )
            assert upper.high == pytest.approx(float(want.high), abs=1e-9)


def test_a_bool_is_not_a_measurement_or_a_number_of_decimals():
    # bool is an int to Python: a pass/fail flag in the data must not be ranked.
    assert npm.complete_blocks([(1.0, True), (1.0, 2.0)]) == (((1.0, 2.0),), (0,))
    with pytest.raises(ValueError):
        npm.wilcoxon_signed_rank([1.0, 2.0], decimals=True)


def test_wilcoxon_p_is_never_above_one():
    # Both tails hold the middle of the distribution, so twice the smaller one is 1.5.
    assert npm.wilcoxon_signed_rank([1.0, -1.0], decimals=None).p_value == 1.0


def test_hodges_lehmann_interval_exists_when_the_tail_is_exactly_reachable():
    # Five values: the chance of one tail end is exactly 1/32.
    result = npm.hodges_lehmann([1.0, 2.0, 3.0, 4.0, 5.0], decimals=None, confidence=0.9375)
    assert (result.ci_low, result.ci_high, result.confidence_achieved) == (1.0, 5.0, 0.9375)
