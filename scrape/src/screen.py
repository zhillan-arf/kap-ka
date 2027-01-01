"""Generate leads for review. No authors, model scores or misconduct labels."""

import itertools
import json
import math
import os
import random
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal

import numpy as np
from scipy.special import chdtrc, fdtrc, stdtr

from corpus import OUT, index, jats, lines, read_pdf, text

NUMBER = r"-?(?:\d+(?:\.\d+)?|\.\d+)"
BOUNDS = rf"({NUMBER})\s*(?:-|,|to|;|—)\s*({NUMBER})"
INTERVAL = re.compile(rf"({NUMBER})\s*[\[(]\s*{BOUNDS}\s*[\])]\*{{0,3}}", re.I)
PAIR = re.compile(rf"[\[(]?\s*{BOUNDS}\s*[\])]?\*{{0,3}}", re.I)
POINT = re.compile(rf"({NUMBER})\*{{0,3}}")
FRACTION = re.compile(
    r"(?<![\d.,/])([0-9]{1,6})\s*/\s*([1-9]\d{0,5})\s*[,;:]?\s*\(\s*(\d{1,3}(?:\.\d+)?)\s*%\s*\)"
)
TUPLE = re.compile(
    rf"(?<![\w])([tF]|χ2|χ²|chi2)\s*\(\s*(\d{{1,5}})(?:\s*,\s*(\d{{1,5}}))?\s*\)\s*=\s*({NUMBER})\s*[,;]\s*p\s*=\s*({NUMBER})",
    re.I,
)
COUNT = re.compile(r"(\d{1,7})\s*\(\s*(\d{1,3}(?:\.\d+)?)\s*%?\s*\)")
N = re.compile(r"(?<![a-z])n\s*=\s*(\d{1,7})(?!\d|[.,]\d)", re.I)
NUM = re.compile(NUMBER)
ESTIMATE = re.compile(
    r"\b(?:[ac]?o[dr]|[ac]?rr|[ac]?hr|[ac]?pr|odds ratio|hazard ratio|risk ratio|estimate|sensitivity|specificity|prevalence|auc|effect size|coefficient|beta|mean difference|risk difference|percentage|proportion)\b",
    re.I,
)
CI = re.compile(r"(?:\bCI\b|95\s*%\s*CI|confidence interval)", re.I)
EXCLUDE = re.compile(r"weight(ed|ing)|imput|adjusted percent|person.year", re.I)


def clean(t):
    return re.sub(r"[\u200b\u00ad\u2060\ufeff]", "", t.translate(str.maketrans("−–‐‑", "----")))


def uncertainty(s):
    return 0.5 * 10 ** (-len(s.partition(".")[2]))


def pct_error(a, n, p):
    if n <= 0 or a < 0 or a > n or not 0 <= float(p) <= 100:
        return None
    # Exact half-last-place bound, including either way of rounding ties.
    digits = len(p.partition(".")[2])
    scale = 10**digits
    delta = abs(100 * scale * a - int(Decimal(p) * scale) * n)
    return delta / (n * scale) if delta * 2 > n else 0


def outside(point, lower, upper):
    x, lo, u = map(float, (point, lower, upper))
    return max(
        0.0,
        lo - x - uncertainty(point) - uncertainty(lower),
        x - u - uncertainty(point) - uncertainty(upper),
        lo - u - uncertainty(lower) - uncertainty(upper),
    )


RATIO = re.compile(
    r"\b(?:[ac]?or|[ac]?hr|[ac]?rr|[ac]?pr|odds ratio|risk ratio|hazard ratio|prevalence ratio)\b", re.I
)
PV = re.compile(r"\s*p[\s.-]*(?:value)?\s*\*?\s*", re.I)


def agreement(trip, p):
    """Return distance past the threshold only on unambiguous disagreement."""
    est, lo, hi = trip
    if not 0 < float(lo) <= float(est) <= float(hi) or not 0 <= float(p) <= 1:
        return None
    inc = float(lo) + uncertainty(lo) < 1 < float(hi) - uncertainty(hi)
    exc = float(lo) - uncertainty(lo) > 1 or float(hi) + uncertainty(hi) < 1
    sig = float(p) + uncertainty(p) < 0.05
    non = float(p) - uncertainty(p) > 0.05
    if not (inc or exc) or not (sig or non):
        return None
    return abs(float(p) - 0.05) if inc and sig or exc and non else 0


def test_stat(m):
    family, a, b, x, p = m.groups()
    a = int(a)
    if a < 1 or not 0 <= float(p) <= 1 or (family.lower() == "f") != bool(b):
        return
    endpoints = max(abs(float(x)) - uncertainty(x), 0), abs(float(x)) + uncertainty(x)
    if family.lower() == "t":
        c = [float(stdtr(a, -v)) for v in endpoints]
        ranges = [(c[1], c[0]), (2 * c[1], 2 * c[0]), (1 - c[0], 1 - c[1])]
    elif float(x) < 0:
        return
    elif b:
        if int(b) < 1:
            return
        ranges = [tuple(float(fdtrc(a, int(b), v)) for v in reversed(endpoints))]
    else:
        ranges = [tuple(float(chdtrc(a, v)) for v in reversed(endpoints))]
    if all(float(p) + uncertainty(p) < lo or float(p) - uncertainty(p) > hi for lo, hi in ranges):
        return ranges
    return []


def stream_dictionary():
    result = {}
    for seed in (0, 1, 42, 123, 1234):
        std = random.Random(seed)
        for name, arr in [
            ("python", [std.random() for _ in range(8)]),
            ("numpy-legacy", np.random.RandomState(seed).random(8)),
            ("numpy-default", np.random.default_rng(seed).random(8)),
        ]:
            for places in range(3, 7):
                result[tuple(f"{x:.{places}f}" for x in arr)] = (name, seed, places)
    return result


STREAMS = stream_dictionary()


def run_cells(rows):
    for j, col in enumerate(itertools.zip_longest(*rows, fillvalue="")):
        run = []
        for k, cell in enumerate(col):
            if re.fullmatch(r"0\.\d{3,6}", cell):
                run.append(cell)
                if len(run) >= 8 and len(set(map(len, run[-8:]))) == 1:
                    yield (k - 6, j + 1, tuple(run[-8:]))
            else:
                run = []


def fingerprint(row):
    # Preserve printed precision for evidence. Require a high-information row.
    values = NUM.findall(" | ".join(row[1:]))
    if not 7 <= len(values) <= 35 or sum("." in x for x in values) < 5 or len(set(values)) < 6:
        return
    if any(len(x) > 18 for x in values):
        return
    units = max(len(x.partition(".")[2]) for x in values)
    ints = [int(Decimal(x) * (10**units)) for x in values]
    factor = math.gcd(*ints)
    if factor and len(set(ints)) >= 6:
        return tuple(sorted(x // factor for x in ints))


def work(args):
    ref, objects = args
    pdf = read_pdf(objects["pdf"])
    article = objects["pdf"]["sha"][:14]
    hits = []
    counts = Counter()
    prints = []

    def add(check, where, score, detail):
        hits.append(dict(id=article, test=check, where=where, score=round(score, 6), evidence=detail))

    def prose(s, loc):
        counts["text_blocks"] += 1
        for m in FRACTION.finditer(s):
            a, n, p = m.groups()
            err = pct_error(int(a), int(n), p)
            if err is None:
                continue
            counts["frac"] += 1
            if err > 0:
                add("frac", loc, err, s[max(0, m.start() - 90) : m.end() + 90])
        for m in TUPLE.finditer(s):
            ranges = test_stat(m)
            if ranges is None:
                continue
            counts["tuple"] += 1
            if ranges:
                p = float(m[5])
                flip = all((hi < 0.05 and p > 0.05) or (lo > 0.05 and p < 0.05) for lo, hi in ranges)
                add(
                    "tuple",
                    loc,
                    10 * flip + min(abs(p - y) for r in ranges for y in r),
                    [s[max(0, m.start() - 80) : m.end() + 75], ranges],
                )

    for i, page in enumerate(pdf["pages"], 1):
        prose(clean(" ".join(page.split())), f"p{i}")
    counts["placements"] = len(pdf["images"])
    if "xml" not in objects:
        return article, counts, hits, prints, pdf["images"]
    root = jats(objects)
    for i, p in enumerate(
        root.xpath("./front/article-meta/abstract//p|./body//p[not(ancestor::table-wrap)]"), 1
    ):
        prose(clean(text(p)), f"paragraph {i}")
    for ti, t in enumerate(root.iter("table-wrap"), 1):
        label = text(t.find("label")) or f"wrap {ti}"
        caption = clean(text(t.find("caption")))
        for table in t.iter("table"):
            header = clean(" | ".join(text(c) for c in table.xpath("./thead/tr/*")))
            info = (caption + " " + header)[:450]
            ci = bool(CI.search(info))
            cols = table.xpath("./thead/tr[last()]/*")
            group = [clean(text(c)) for c in cols]
            rows = [[clean(text(c)) for c in tr] for tr in table.xpath("./tbody/tr|./tr")]
            counts["tables"] += 1
            simple = not table.xpath(".//*[@rowspan>1 or @colspan>1]")
            for r, j, window in run_cells(rows):
                counts["seed_windows"] += 1
                if window in STREAMS:
                    add("seed", label, 1, [r, j, window, STREAMS[window]])
            for i, row in enumerate(rows, 1):
                loc = f"{label} body row {i}"
                counts["rows"] += 1
                fp = fingerprint(row)
                if fp:
                    prints.append((fp, loc, row[:16]))
                    counts["fingerprint"] += 1
                for j, x in enumerate(row[1:], 1):
                    if len(x) > 80:
                        continue
                    if ci:
                        triple = INTERVAL.fullmatch(x)
                        split = PAIR.fullmatch(x)
                        if triple:
                            trip = triple.groups()
                        elif (
                            split
                            and j >= 2
                            and POINT.fullmatch(row[j - 1])
                            and j < len(group)
                            and CI.search(group[j])
                        ):
                            trip = (POINT.fullmatch(row[j - 1])[1], *split.groups())
                        else:
                            trip = None
                        if trip:
                            counts["interval"] += 1
                            if (
                                len(group) == len(row)
                                and j + 1 < len(row)
                                and PV.fullmatch(group[j + 1])
                                and re.search(r"95\s*%", info)
                                and RATIO.search(group[j] if triple else group[j - 1])
                            ):
                                prob = POINT.fullmatch(row[j + 1])
                                if prob:
                                    gap = agreement(trip, prob[1])
                                    if gap is not None:
                                        counts["null_p"] += 1
                                        if gap:
                                            add("null_p", loc, gap, [j + 1, trip, info, row[:18]])
                            diff = outside(*trip)
                            if diff > 1e-10:
                                score = diff / max(abs(float(trip[0])), 0.001)
                                add(
                                    "interval",
                                    loc,
                                    score,
                                    [j + 1, trip, info, row[:18], bool(ESTIMATE.search(info))],
                                )
                    c = COUNT.fullmatch(x)
                    if (
                        c
                        and simple
                        and len(group) == len(row)
                        and not EXCLUDE.search(info)
                        and "%" in (info + x)
                    ):
                        ns = N.findall(group[j]) or (N.findall(caption) if len(row) == 2 else [])
                        if len(ns) != 1:
                            continue
                        err = pct_error(int(c[1]), int(ns[0]), c[2])
                        if err is not None:
                            counts["percent"] += 1
                            if err > 0:
                                add("percent", loc, err, [j + 1, ns[0], info, row[:16]])
    return article, counts, hits, prints, pdf["images"]


def compare(groups, kind):
    summary = Counter()
    for members in groups.values():
        n = len(members)
        summary["opportunities"] += n
        if n < 2:
            continue
        if n > 12:
            summary["common"] += 1
            continue
        different = len({m[0] for m in members}) > 1
        summary["cross" if different else "within"] += 1
        summary["matched_pairs"] += math.comb(n, 2)
        yield {"kind": kind, "cross": different, "members": members}
    print(kind, summary, "all unordered opportunities", math.comb(summary["opportunities"], 2))


def main():
    t = time.monotonic()
    os.umask(0o077)
    docs = index()
    print("records", len(docs), "unique pdf", len({row["pdf"]["sha"] for row in docs.values()}))
    if len({obj["pdf"]["sha"][:14] for obj in docs.values()}) != len(docs):
        raise ValueError("Duplicate PDF or hash prefix. Group aliases before review.")
    hashed = defaultdict(list)
    images = defaultdict(list)
    totals = Counter()
    tested = Counter()
    hitdocs = Counter()
    with ProcessPoolExecutor(6) as pool, (OUT / "leads.jsonl").open("w") as f:
        for article, counts, hits, prints, pics in pool.map(work, docs.items(), chunksize=12):
            totals.update(counts)
            tested.update([k for k, v in counts.items() if v])
            hitdocs.update(set(h["test"] for h in hits))
            for h in hits:
                print(json.dumps(h, ensure_ascii=False), file=f)
            for fp, loc, row in prints:
                hashed[fp].append([article, loc, row])
            for page, w, h, digest, box in pics:
                images[w, h, digest].append([article, page, w, h, box])
    with (OUT / "matches.jsonl").open("w") as f:
        for group, kind in [(hashed, "row"), (images, "image")]:
            for h in compare(group, kind):
                print(json.dumps(h, ensure_ascii=False), file=f)
    hits = Counter(h["test"] for h in lines(OUT / "leads.jsonl"))
    print("tests", totals, "eligible documents", tested, "leads", hits, "documents with leads", hitdocs)
    print("seconds", time.monotonic() - t)


if __name__ == "__main__":
    main()
