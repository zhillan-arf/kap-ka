import pytest
from conftest import document

from paper_eval.checks import MAX_EXHIBITS, deterministic


def result(text, check_id):
    checks, findings, _ = deterministic(document(text))
    return next(c for c in checks if c.id == check_id), [
        f for f in findings if f.check_id == check_id
    ]


@pytest.mark.parametrize(
    "expr,flag",
    [
        ("t(38) = 2.10, p = .004", True),
        ("t(38) = −2.10, p = .042", False),
        ("t(38) = 2.10, p = .021", False),
        ("t(38) = 2.10, p = .043", False),
        ("t(38) = 2,10; p < 0,05", False),
        ("t(38) = 2.10; p < .01", True),
        ("t(38) = 2.10; p > .10", False),  # Includes the other one-sided alternative.
        ("t(38) = 2.10; p = 1.12", True),
        ("r(38) = 0.50, p = 0.001", False),
        ("z = 1.960, p = .050", False),
        ("z = 1.960, p ≤ .001", True),
        ("χ²(1) = 3.84, p = .05", False),
        ("chi-square (1) = 3.84, p = .002", True),
        ("F(1,38) = 4.41, p = 0.042", False),
        ("F(1,38) = 4.41, p = 0.001", True),
    ],
)
def test_p_value_intervals(expr, flag):
    check, findings = result(expr, "statistics")
    assert check.tested == 1
    assert bool(findings) == flag
    if flag:
        assert findings[0].evidence[0].quote == expr
        assert findings[0].status == "unresolved"
        assert findings[0].details["allowed_p_bounds"]


@pytest.mark.parametrize(
    "expr",
    [
        "Bonferroni corrected t(38) = 2.10, p = .004",
        "r(0) = 0.1, p < .001",
        "F(1,0) = 2.4, p < .001",
        "r(21) = 2.2, p = .003",
        "A survey (p = .04).",
        "t(38) = 2.10, p = 3.0e-10",
        "t(38) = 2.10, p = 1.2 × 10^-4",
    ],
)
def test_unsupported_statistics(expr):
    check, findings = result(expr, "statistics")
    assert not findings and check.tested == 0


@pytest.mark.parametrize(
    "text,expected",
    [
        ("An integer score n = 8, M = 2.12", 0),  # Exact .125 midpoint
        ("An integer score n = 8, M = 2.13", 0),
        ("An integer score n = 8, M = −2.14", 1),
        ("Bilangan bulat n=12, rata-rata=2,31", 1),
        ("Continuous n=12, M=2.31", 0),
        ("A weighted integer scale n=12, M=2.31", 0),
        ("A composite integer scale n=12, M=2.31", 0),
    ],
)
def test_mean_assumptions(text, expected):
    check, findings = result(text, "integer_means")
    assert check.flagged == len(findings) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("8 of 80 (12%)", 1),
        ("8 dari 80 (10,00%)", 0),
        ("2/3 (66.7%)", 0),
        ("1/8 (12%)", 0),
        ("weighted 2/3 (80%)", 0),
        ("1/0 (88%)", 0),
        ("7/5 (140%)", 1),
    ],
)
def test_rounding_proportions(text, expected):
    assert result(text, "proportions")[0].flagged == expected


def test_numeric_fingerprint_robust_to_reordering_and_scaling():
    checks, findings, _ = deterministic(
        document(
            "Benchmark 1.1 2.1 3.1 4.1 5.1 6.1",
            "Contrast 12.2 10.2 8.2 6.2 4.2 2.2\nOther 12.2 10.2 8.2 6.2 4.2 2.1",
        )
    )
    assert len(findings) == 1
    assert findings[0].details["second_over_first"] == 2
    assert [ref.page for ref in findings[0].evidence] == [1, 2]
    assert next(c for c in checks if c.id == "numeric_rows").tested == 3


def test_exhibit_budget_preserves_counts():
    check, findings = result("2/3 (75%)\n" * 60, "proportions")
    assert check.flagged == check.tested == 60
    assert len(findings) == MAX_EXHIBITS


@pytest.mark.parametrize("label", ["Two-sided", "two tailed", "Dua arah"])
def test_explicit_two_sided_test_excludes_one_tailed_answer(label):
    check, findings = result(f"{label} t(38) = 2.10, p = .021", "statistics")
    assert check.flagged == 1
    assert len(findings[0].details["allowed_p_bounds"]) == 2


@pytest.mark.parametrize(
    "expr,flag",
    [
        ("OR = 1.43, 95% CI [1.11, 1.72], p = .63", True),
        ("HR = 1.43, 95% CI [1.11, 1.72], p = .03", False),
        ("RR: 1.1 (95% CI 0.9 to 1.2), p < 0.05", True),
        ("Relative risk = 0.8 (95% CI 0.7–0.9), P > 0.05", True),
        ("MD = 0.2, CI 95%: -0.3 to 0.5, p = .8", False),
        ("Mean difference = -1.11 (95% CI −1.4 to −0.9), p ≥ .10", True),
        ("Risk difference = 0.04, 95% confidence interval [0.02, 0.08], p ≤ .04", False),
        ("RD = 0,02; IK 95%: −0,03 sampai 0,08; p = 0,001", True),
        ("odds ratio = 2.30, 95% CI (1.9-2.8), p = 0.003", False),
    ],
)
def test_confidence_interval_decisions(expr, flag):
    check, findings = result(expr, "confidence_intervals")
    assert check.tested == 1
    assert bool(findings) == flag
    if flag:
        assert findings[0].evidence[0].quote == expr
        assert "matched two-sided" in findings[0].observation


@pytest.mark.parametrize(
    "expr",
    [
        "OR = 1.1, 95% CI [1.00, 1.5], p = .92",
        "RD = 0.1, 95% CI [0, 0.3], p = .01",
        "OR = 1.1, 95% CI [0.98, 1.5], p = .05",
        "OR = 1.1, 95% CI [0.98, 1.5], p ≤ .05",
        "OR = 1.1, 95% CI [0.98, 1.5], p < .10",
        "OR = 1.1, 95% CI [0.98, 1.5], p > .01",
        "OR = 1.1, 99% CI [0.98, 1.5], p < .01",
        "OR = 1.1, 95% CI [1.50, 0.9], p < .01",
        "OR = 1.1, 95% CI [-1.0, 1.5], p < .01",
        "OR = 1.1, 95% CI [1.20, 1.5], p > .05",
        "one-sided HR = 1.1, 95% CI [0.98, 1.5], p = .03",
        "bootstrap HR = 1.1, 95% CI [0.98, 1.5], p = .03",
        "Adjusted RR = 1.1, 95% CI [0.98, 1.5], p = .03",
        "log OR = 1.1, 95% CI [0.98, 1.5], p = .03",
        "non-inferiority MD = 0.3, 95% CI [0.1, 0.5], p = .56",
        "RR = 1.1, 95% CI [1.03, 1.5], p = 1.0e-2",
        "RR = 1.1, 95% CI [1.03, 1.5], p = 1 × 10^−5",
        "ES = 2.3, 95% CI [1.20, 2.5], p > .05",
    ],
)
def test_confidence_interval_abstains(expr):
    check, findings = result(expr, "confidence_intervals")
    assert check.tested == 0 and not findings


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Integer scores n=2, M=1.50, SD=0.71", False),  # sample SD of 1,2
        ("Integer scores n=2, M=1.50, SD=0.50", False),  # population SD
        ("Integer scores n=2, M=1.50, SD=0.60", True),
        ("Integer scores n=2, M=1.50, SD=0.00", True),
        ("Bilangan bulat n = 2; rata-rata = 1,50; simpangan baku = 0,71", False),
        ("Integer scores n=4, M=2.00, standard deviation=0.50", True),  # parity
        ("Integer scores n=4, M=-1.00, standard deviation=0.00", False),
        ("Whole number score n=8, mean=2.12, SD=0.35", False),  # rounding tie
    ],
)
def test_integer_dispersion(text, expected):
    check, findings = result(text, "integer_sd")
    assert check.tested == 1 and bool(findings) == expected
    if expected:
        assert findings[0].evidence[0].quote.endswith(text.split("=", 2)[-1])
        assert findings[0].details["first_sum"] <= findings[0].details["last_sum"]


@pytest.mark.parametrize(
    "text",
    [
        "Integer score n=4, M=2.01, SD=0.3",  # already flagged for mean
        "Integer score n=1, M=2.00, SD=0.50",
        "Integer score n=4, M=2.00, SD=-1.50",
        "Integer score n=4, M=2.00, SD=1.0e-2",
        "Continuous score n=4, M=2.00, SD=0.50",
        "Integer composite n=4, M=2.00, SD=0.50",
        "Weighted integer n=4, M=2.00, SD=0.50",
        "Integer score n=4, M=2.00, SE=0.50",
        "Integer score n=500, M=2, SD=1.23",
    ],
)
def test_unsupported_deviations(text):
    check, findings = result(text, "integer_sd")
    assert not findings and not check.tested


def test_all_small_integer_samples_survive_rounding():
    from itertools import combinations_with_replacement
    from statistics import mean, pstdev, stdev

    for n in range(2, 7):
        for observations in combinations_with_replacement(range(-2, 3), n):
            for sd in (stdev(observations), pstdev(observations)):
                expr = f"Integer scale n={n}, M={mean(observations):.2f}, SD={sd:.2f}"
                checks, flags, _ = deterministic(document(expr))
                assert not flags, (observations, expr)
                assert next(c for c in checks if c.id == "integer_sd").tested == 1
