"""Bounded, deterministic screens. Each candidate retains its inputs and an alternative."""

import hashlib
import itertools
import re
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from math import ceil, floor, gcd, sqrt

from scipy import special

from .extraction import Extraction, Feature, Page
from .models import Anchor, Box, Check, Finding, Fingerprint

MAX_EXHIBITS = 20
MAX_TESTS = 5000


@dataclass
class Screen:
    id: str
    procedure: str
    tested: int = 0
    skipped: int = 0
    flagged: int = 0
    findings: list[Finding] = field(default_factory=list)

    def flag(
        self,
        title: str,
        observation: str,
        anchors: list[Anchor],
        alternative: str,
        next_step: str,
        **details,
    ):
        self.flagged += 1
        if self.flagged <= MAX_EXHIBITS:
            self.findings.append(
                Finding(
                    id=f"{self.id}-{self.flagged}",
                    check_id=self.id,
                    title=title,
                    observation=observation,
                    evidence=anchors,
                    alternative=alternative,
                    next_step=next_step,
                    details=details,
                )
            )

    def summary(self, note: str = "", *, incomplete: bool = False) -> Check:
        status = "flagged" if self.flagged else "no_flag" if self.tested else "not_applicable"
        if self.skipped:
            note += f" Skipped {self.skipped} candidates outside the rule or budget."
        if self.flagged > MAX_EXHIBITS:
            note += f" Showing the first {MAX_EXHIBITS} candidate groups."
        return Check(
            id=self.id,
            procedure=self.procedure,
            status="incomplete" if incomplete or (self.skipped and not self.tested) else status,
            tested=self.tested,
            flagged=self.flagged,
            skipped=self.skipped,
            note=note.strip(),
        )


def decimal(value: str) -> Decimal:
    return Decimal(value.replace(",", ".").replace("−", "-"))


def uncertainty(value: Decimal) -> Decimal:
    # Half a unit in the last printed place. Include both tie endpoints conservatively.
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int):
        raise ValueError("Expected a finite decimal")
    return Decimal(5).scaleb(exponent - 1)


def anchor(page: Page, match: re.Match) -> Anchor:
    return Anchor(page=page.number, quote=match.group(), locator=f"text offset {match.start()}")


def context(page: Page, match: re.Match) -> str:
    return page.text[max(0, match.start() - 85) : match.end() + 45]


COUNT = re.compile(
    r"(?<![\w.,])(?P<x>\d{1,8})\s*(?:/|\bof\b|\bdari\b)\s*(?P<n>\d{1,8})"
    r"\s*\(\s*(?P<pct>\d{1,3}(?:[.,]\d{1,5})?)\s*%\s*\)",
    re.I,
)
WEIGHTED = re.compile(
    r"\b(weighted|adjusted|imputed|pooled|tertimbang|berbobot|disesuaikan)\b", re.I
)


def proportions(page: Page, screen: Screen):
    for m in COUNT.finditer(page.text):
        x, n = int(m["x"]), int(m["n"])
        if not n or WEIGHTED.search(context(page, m)) or screen.tested >= MAX_TESTS:
            screen.skipped += 1
            continue
        observed = decimal(m["pct"])
        tolerance = uncertainty(observed)
        actual = Decimal(100 * x) / n
        screen.tested += 1
        if x > n or observed > 100 or abs(actual - observed) > tolerance:
            screen.flag(
                "Check the reported proportion",
                f"{x} of {n} gives {actual:.6g}% compared with {observed}%.",
                [anchor(page, m)],
                "The percentage could use a different base, weights or a different table row.",
                "Verify the source cells, denominator and weighting before recomputing.",
                numerator=x,
                denominator=n,
                reported=str(observed),
                tolerance=str(tolerance),
                calculated=float(actual),
            )


VALUE = r"[+−-]?(?:\d{1,6}(?:[.,]\d{1,8})?|[.,]\d{1,8})"
MEAN = re.compile(
    rf"\bn\s*=\s*(?P<n>[1-9]\d{{0,5}})\s*[,;:]?\s*"
    rf"(?:M|mean|rata-rata)\s*=\s*(?P<m>{VALUE})(?![\dEe%]|[.,]\d)",
    re.I,
)
INTEGER = re.compile(r"\b(integer(?:-valued)?|whole[- ]number|bilangan bulat)\b", re.I)
SD = re.compile(
    rf"\s*[,;:(]?\s*(?:SD|standard deviation|simpangan baku|deviasi standar)\s*=\s*"
    rf"(?P<sd>{VALUE})(?![\dEe%×]|[.,]\d|\s*×)",
    re.I,
)


def sd_consistent(n: int, sums: range, sd: Decimal) -> bool:
    """Necessary integer conditions only. Never reconstruct individual observations."""
    delta = uncertainty(sd)
    low = Fraction(max(Decimal(0), sd - delta)) ** 2
    high = Fraction(sd + delta) ** 2
    # For integer observations with sum S and sum of squares Q, let D = nQ - S².
    # The minimum D occurs when observations differ by at most one. Q and S have
    # the same parity, so all possible D values differ from that minimum by 2n*k.
    for divisor in (n - 1, n):
        lo, hi = ceil(n * divisor * low), floor(n * divisor * high)
        for total in sums:
            remainder = total % n
            minimum = remainder * (n - remainder)
            first = max(lo, minimum)
            first += (minimum - first) % (2 * n)
            if first <= hi:
                return True
    return False


def means(page: Page, screen: Screen, deviations: Screen):
    for m in MEAN.finditer(page.text):
        spread = SD.match(page.text, m.end())
        end = spread.end() if spread else m.end()
        nearby = page.text[max(0, m.start() - 85) : end + 45]
        if (
            not INTEGER.search(nearby)
            or WEIGHTED.search(nearby)
            or screen.tested >= MAX_TESTS
            or re.search(r"multi[- ]?item|composite|subscale", nearby, re.I)
        ):
            screen.skipped += 1
            if spread:
                deviations.skipped += 1
            continue
        n = int(m["n"])
        mean = decimal(m["m"])
        tolerance = uncertainty(mean)
        lo, hi = n * (mean - tolerance), n * (mean + tolerance)
        screen.tested += 1
        sums = range(ceil(lo), floor(hi) + 1)
        if not sums:
            screen.flag(
                "Mean incompatible with an integer sum",
                f"Under the stated integer assumption no integer lies in [{lo}, {hi}].",
                [anchor(page, m)],
                "Item averages, missing responses or weights change the feasible sums.",
                "Verify that n counts unweighted single integer observations and check the scale.",
                n=n,
                mean=str(mean),
                lower_sum=str(lo),
                upper_sum=str(hi),
                context=nearby,
            )
        if not spread:
            continue
        sd = decimal(spread["sd"])
        # Avoid double counting a mean that already rules out every integer total.
        if n < 2 or sd < 0 or not 1 <= len(sums) <= 128 or deviations.tested >= MAX_TESTS:
            deviations.skipped += 1
            continue
        deviations.tested += 1
        if not sd_consistent(n, sums, sd):
            deviations.flag(
                "Mean and SD incompatible with integer observations",
                f"For n = {n} and mean {mean}, no eligible integer total permits SD {sd} "
                "under the minimum spread and parity constraints with either divisor.",
                [
                    Anchor(
                        page=page.number,
                        quote=page.text[m.start() : end],
                        locator=f"text offset {m.start()}",
                    )
                ],
                "The SD might describe a different subset, a transformed scale or a standard error.",
                "Check the original scale, observation count, precision and dispersion label.",
                n=n,
                mean=str(mean),
                sd=str(sd),
                first_sum=sums.start,
                last_sum=sums.stop - 1,
                context=nearby,
            )


P_VALUE = rf"\bp\s*(?P<rel><=|>=|[=<>≤≥])\s*(?P<p>{VALUE})(?![\dEe×%]|[.,]\d|\s*×)"
STAT = re.compile(
    rf"(?<!\w)(?:(?P<test>t|r|F|χ²|χ\^2|chi[- ]?square[d]?)\s*\(\s*(?P<df>\d{{1,6}})"
    rf"(?:\s*,\s*(?P<df2>\d{{1,6}}))?\s*\)|(?P<z>z))\s*=\s*(?P<stat>{VALUE})"
    rf"\s*[,;]?\s*{P_VALUE}",
    re.I,
)
CORRECTION = re.compile(
    r"\b(adjusted|corrected|bonferroni|holm|FDR|bootstrap|permutation|"
    r"one[- ]tailed|one[- ]sided|satu arah|koreksi|disesuaikan)\b",
    re.I,
)
TWO_SIDED = re.compile(r"\b(two[- ](?:tailed|sided)|dua arah)\b", re.I)


def probability_intervals(kind: str, df: int, df2: int, stat: Decimal) -> list[tuple[float, float]]:
    """Conventional null distributions. Bound the true statistic before recomputing p."""
    delta = uncertainty(stat)
    lo, hi = max(float(abs(stat) - delta), 0), float(abs(stat) + delta)
    if kind in ("t", "r", "z"):
        if kind == "r" and (abs(stat) > 1 or lo >= 1):
            return []

        def tail(x: float) -> float:
            if kind == "z":
                return float(special.ndtr(-x))
            if kind == "r":
                if x >= 1:
                    return 0.0
                x *= sqrt(df / (1 - x * x))
            return float(special.stdtr(df, -x))

        a, b = tail(hi), tail(lo)
        # Permit one- and two-sided interpretations if direction is unspecified.
        return [(2 * a, 2 * b), (a, b), (1 - b, 1 - a)]
    if stat < 0:
        return []
    if kind == "f":
        return [(float(special.fdtrc(df, df2, hi)), float(special.fdtrc(df, df2, lo)))]
    return [(float(special.chdtrc(df, hi)), float(special.chdtrc(df, lo)))]


def statistics(page: Page, screen: Screen):
    for m in STAT.finditer(page.text):
        kind = (m["test"] or "z").lower()
        df, df2 = int(m["df"] or 0), int(m["df2"] or 0)
        nearby = context(page, m)
        if (
            CORRECTION.search(nearby)
            or (kind != "z" and not df)
            or (kind == "f") != (m["df2"] is not None)
            or (kind == "f" and not df2)
            or screen.tested >= MAX_TESTS
        ):
            screen.skipped += 1
            continue
        stat, reported = decimal(m["stat"]), decimal(m["p"])
        intervals = probability_intervals(kind, df, df2, stat)
        if TWO_SIDED.search(nearby):
            intervals = intervals[:1]
        if not intervals:
            screen.skipped += 1
            continue
        screen.tested += 1
        tolerance = uncertainty(reported)
        rel = m["rel"]
        if rel == "=":
            lower, upper = float(reported - tolerance), float(reported + tolerance)
        elif rel in ("<", "<=", "≤"):
            lower, upper = 0.0, float(reported)
        else:
            lower, upper = float(reported), 1.0
        # Do not make a decision on machine-precision differences at a rounding boundary.
        if 0 <= reported <= 1 and any(
            a <= upper + 1e-14 and b >= lower - 1e-14 for a, b in intervals
        ):
            continue
        a, b = intervals[0]
        tail = "two-sided" if kind in ("t", "z", "r") else "upper-tail"
        screen.flag(
            "Test statistic and p value disagree",
            f"Expected {tail} p in [{a:.7g}, {b:.7g}] after rounding. Reported p {rel} {reported}.",
            [anchor(page, m)],
            "A correction, different tail, nonstandard test or transcription error may explain it.",
            "Compare the original analysis output, row, degrees of freedom and correction policy.",
            statistic=kind,
            value=str(stat),
            df=df,
            df2=df2,
            reported=str(reported),
            relation=rel,
            allowed_p_bounds=[v for interval in intervals for v in interval],
            context=nearby,
        )


CI = re.compile(
    r"\b(?:(?P<ratio>OR|RR|HR|odds ratio|risk ratio|relative risk|hazard ratio)"
    r"|(?P<difference>MD|RD|mean difference|risk difference))"
    rf"\s*(?:=|:)\s*(?P<estimate>{VALUE})\s*[,;(]?\s*"
    r"(?:95\s*%\s*(?:CI|IK|confidence interval)|(?:CI|IK)\s*95\s*%)"
    rf"\s*[:=]?\s*[\[(]?\s*(?P<lo>{VALUE})\s*(?:to|sampai|[,;–-])\s*(?P<hi>{VALUE})"
    rf"\s*[\])]?\s*[,;]?\s*{P_VALUE}",
    re.I,
)
UNMATCHED = re.compile(
    r"\b(non[- ]?inferiority|equivalence|interaction|trend|exact|bayesian|credible|"
    r"equivalence margin|log[- ](?:odds|risk|hazard|or|rr|hr))\b",
    re.I,
)
ALPHA = Decimal("0.05")


def significance(relation: str, p: Decimal) -> bool | None:
    """Only classify a reported probability if the entire supported range is decisive."""
    if not 0 <= p <= 1:
        return None
    if relation == "=":
        if p + uncertainty(p) < ALPHA:
            return True
        if p - uncertainty(p) > ALPHA:
            return False
    if (relation in ("<", "<=", "≤") and 0 < p < ALPHA) or (p == ALPHA and relation == "<"):
        return True
    if (relation in (">", ">=", "≥") and ALPHA < p < 1) or (p == ALPHA and relation == ">"):
        return False
    return None


def confidence_intervals(page: Page, screen: Screen):
    for m in CI.finditer(page.text):
        nearby = context(page, m)
        null = Decimal(1 if m["ratio"] else 0)
        lo, hi, estimate = decimal(m["lo"]), decimal(m["hi"]), decimal(m["estimate"])
        significant = significance(m["rel"], decimal(m["p"]))
        if (
            significant is None
            or lo >= hi
            or not lo <= estimate <= hi
            or (m["ratio"] and lo < 0)
            or abs(lo - null) <= uncertainty(lo)
            or abs(hi - null) <= uncertainty(hi)
            or CORRECTION.search(nearby)
            or UNMATCHED.search(nearby)
            or screen.tested >= MAX_TESTS
        ):
            screen.skipped += 1
            continue
        screen.tested += 1
        contains_null = lo < null < hi
        if contains_null == significant:
            screen.flag(
                "Check the confidence interval and p value together",
                f"The 95% interval {'includes' if contains_null else 'excludes'} {null} "
                f"while p {m['rel']} {m['p']}. These would disagree for a matched two-sided test.",
                [anchor(page, m)],
                "The interval and test may use different estimators, hypotheses or corrections.",
                "Verify the null, tail, analysis population and interval method in the original output.",
                effect=m["ratio"] or m["difference"],
                null=str(null),
                lower=str(lo),
                upper=str(hi),
                reported=m["p"],
                relation=m["rel"],
                context=nearby,
            )


ROW_NUMBER = re.compile(r"(?<![\w.,])[−+-]?\d{1,8}(?:[.,]\d{1,6})?(?![\w.,])")


def table_rows(pages: list[Page], screen: Screen, fingerprints: list[Fingerprint]):
    # Group on a scale-free multiset of numbers. Integer arithmetic avoids float collisions.
    index: dict[tuple[int, ...], list[tuple[int, Anchor]]] = {}
    for page in pages:
        for line_no, line in enumerate(page.text.splitlines(), 1):
            if not 15 <= len(line) <= 400 or not re.search(r"\d[.,]\d", line):
                continue
            values = [int(decimal(x) * 1_000_000) for x in ROW_NUMBER.findall(line)]
            if not 6 <= len(values) <= 30 or len(set(values)) < 5:
                continue
            if screen.tested >= MAX_TESTS:
                screen.skipped += 1
                continue
            screen.tested += 1
            scale = gcd(*values)
            key = tuple(sorted(x // scale for x in values))
            checksum = hashlib.sha256(str(key).encode()).hexdigest()
            fingerprints.append(
                Fingerprint(
                    kind="numeric_row",
                    sha256=checksum,
                    page=page.number,
                    line=line_no,
                    numeric_scale=scale,
                )
            )
            index.setdefault(key, []).append(
                (scale, Anchor(page=page.number, quote=line, locator=f"line {line_no}"))
            )
    for group in index.values():
        if len(group) < 2:
            continue
        screen.flag(
            "Matching numeric rows",
            f"{len(group)} lines contain the same numbers up to ordering and a common positive factor.",
            [ref for _, ref in group[:4]],
            "Repeated benchmarks, translated tables or a unit conversion may be appropriate.",
            "Verify table boundaries, labels, precision, common inputs and attribution.",
            second_over_first=group[1][0] / group[0][0],
            occurrences=len(group),
        )


def figures(pages: list[Page], screen: Screen, kind: str):
    groups: dict[str, dict[tuple[int, Box], Feature]] = {}
    for page in pages:
        for feature in page.features:
            if feature.kind != kind:
                continue
            key = (page.number, feature.box)
            groups.setdefault(feature.sha256, {})[key] = feature
    n = sum(len(g) for g in groups.values())
    screen.tested = n * (n - 1) // 2
    for sha, group in groups.items():
        if len(group) < 2:
            continue
        refs = [Anchor(page=p, box=box, locator=kind) for p, box in itertools.islice(group, 4)]
        details = {"sha256": sha, "occurrences": len(group)}
        if kind == "image":
            screen.flag(
                "Repeated embedded image",
                "The decoded source image has identical dimensions and RGB pixels at multiple placements.",
                refs,
                "Shared controls, logos, crops of the same source or masks can explain reuse.",
                "Compare visible regions, legends, placement and original image identifiers.",
                **details,
            )
        else:
            first, second = itertools.islice(group.values(), 2)
            a, b, c, d = first.box
            e, f, g, h = second.box
            sx, sy = (g - e) / (c - a), (h - f) / (d - b)
            screen.flag(
                "Matching vector traces",
                f"Two or more polylines share {first.points} normalized points, including fluctuations.",
                refs,
                "A common reference, schematic or shared instrument background may be intentional.",
                "Verify independent-run labels, raw exports, axis transforms and plotting instructions.",
                points=first.points,
                second_xy_scale=[sx, sy],
                second_xy_offset=[e - sx * a, f - sy * b],
                **details,
            )


def repeated_regions(pages: list[Page], screen: Screen) -> str:
    points = pairs = 0
    for page in pages:
        for feature in page.features:
            scan = feature.regions
            if not scan:
                continue
            screen.tested += 1
            points += scan.keypoints
            pairs += scan.candidate_pairs
            match = scan.match
            if not match:
                continue
            screen.flag(
                "Similar textured regions within one image",
                f"{match.patches} separated patches align after {90 * match.clockwise_turns}° "
                f"clockwise rotation and a {match.translation} pixel shift in the comparison grid. "
                f"Minimum grayscale correlation {match.min_correlation:.3f}.",
                [
                    Anchor(page=page.number, box=box, locator="matched region")
                    for box in match.boxes
                ],
                "A shared reference, inset, repeated illustration or overlapping fields may be intentional.",
                "Check both visible regions, their legends and disclosure. Ask for the uncropped originals and placement history.",
                source_sha256=feature.sha256,
                grid_reduction=scan.reduction,
                clockwise_degrees=match.clockwise_turns * 90,
                translation=list(match.translation),
                patches=match.patches,
                min_correlation=match.min_correlation,
                keypoints=scan.keypoints,
                candidate_pairs=scan.candidate_pairs,
            )
    return f"Tested distinct source images. {points} ORB keypoints and {pairs} candidate pairs. At most one match per image."


def deterministic(doc: Extraction) -> tuple[list[Check], list[Finding], list[Fingerprint]]:
    screens = [
        Screen("proportions", "Compare x of n (p%) with 100x/n, allowing half a last-place unit."),
        Screen(
            "integer_means",
            "GRIM feasibility for adjacent n and mean with explicit integer context. Include both rounding ties.",
        ),
        Screen(
            "integer_sd",
            "Test minimum variance and integer parity for adjacent n, mean and SD. Allow both n and n−1 divisors, rounding ties and up to 128 possible sums.",
        ),
        Screen(
            "statistics",
            "Recompute conventional t, F, chi-square, Pearson r(df) and z probabilities with SciPy. Allow last-place rounding and plausible tails.",
        ),
        Screen(
            "confidence_intervals",
            "Compare a labeled effect's 95% interval with the adjacent p value at 0.05. Assume matched two-sided methods and allow rounding.",
        ),
        Screen(
            "numeric_rows",
            "Compare lines of 6–30 values with ≥5 distinct and a decimal. Sort and divide by the integer GCD at six-place scale.",
        ),
        Screen(
            "images",
            "Group decoded RGB pixels and dimensions by SHA-256. Test distinct placements of top-level images ≥64 px per side.",
        ),
        Screen(
            "regions",
            "Search selected top-level images ≥192 px per side for translations and quarter-turns. Require five non-overlapping 31×31 textured patches with correlation ≥0.97 and one common transform.",
        ),
        Screen(
            "traces",
            "Compare open top-level x-increasing stroked paths of 12–4096 points with ≥3 turns. Normalize each axis to 0–1000 and round to integers.",
        ),
    ]
    by_id = {s.id: s for s in screens}
    for page in doc.pages:
        proportions(page, by_id["proportions"])
        means(page, by_id["integer_means"], by_id["integer_sd"])
        statistics(page, by_id["statistics"])
        confidence_intervals(page, by_id["confidence_intervals"])
    fingerprints = [
        Fingerprint(kind=f.kind, sha256=f.sha256, page=p.number, box=f.box)
        for p in doc.pages
        for f in p.features
    ]
    table_rows(doc.pages, by_id["numeric_rows"], fingerprints)
    figures(doc.pages, by_id["images"], "image")
    figures(doc.pages, by_id["traces"], "trace")
    pair_note = "Counts refer to candidate pairs. Flags group matching objects."
    notes = {
        "images": pair_note,
        "traces": pair_note,
        "regions": repeated_regions(doc.pages, by_id["regions"]),
    }
    summaries = [
        s.summary(notes.get(s.id, "Only explicit supported formats were tested.")) for s in screens
    ]
    return summaries, [finding for s in screens for finding in s.findings], fingerprints
