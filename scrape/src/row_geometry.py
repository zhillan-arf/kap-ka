"""Check the geometry of the first two line anchors in the PDF-only repeated-row alerts."""

import json
import math
import os
import signal
from collections import Counter, defaultdict
from contextlib import closing
from functools import lru_cache

import pypdfium2 as pdfium
import pypdfium2.raw as api

from baseline_stats import complete_baseline
from corpus import OUT, file_for, index
from profile_docs import setup


def native_lines(full):
    # Indices remain positions in the underlying PDFium character list, even when it
    # contains characters not returned by get_text_bounded().
    offset = 0
    for line in full.splitlines(keepends=True):
        clean = " ".join(line.replace("\x00", "").split())
        if clean:
            yield clean, [offset + i for i, c in enumerate(line) if c in "0123456789"]
        offset += len(line)


def anchored_lines(tp):
    if not 0 < tp.count_chars() <= 120000:
        return
    full = "".join(chr(api.FPDFText_GetUnicode(tp, i)) for i in range(tp.count_chars()))
    bounded = [s for s, _ in native_lines(tp.get_text_bounded())]
    raw = defaultdict(list)
    for s, digits in native_lines(full):
        raw[s].append(digits)
    counts = Counter(bounded)
    seen = Counter()
    for j, s in enumerate(bounded, 1):
        if len(raw[s]) == counts[s]:
            yield (f"line {j}", s), raw[s][seen[s]]
            seen[s] += 1


def get_digits(page):
    with closing(page.get_textpage()) as tp:
        rows = {}
        for (locator, quote), indices in anchored_lines(tp):
            if len(indices) < 6 or len(quote) > 400:
                continue
            boxes = [tp.get_charbox(j) for j in indices]
            if any(not all(map(math.isfinite, b)) or b[0] >= b[2] or b[1] >= b[3] for b in boxes):
                continue
            rows[(locator, quote)] = boxes
        return rows


def compare(a, b, boxes, tol=1.0):
    def digits(quote):
        return "".join(c for c in quote if c in "0123456789")

    if digits(a["quote"]) != digits(b["quote"]):
        return "different digit stream", None
    first, second = [boxes(v["page"]).get((v["locator"], v["quote"])) for v in [a, b]]
    if not first or not second:
        return "unmapped", None
    diff = max(abs(x - y) for u, v in zip(first, second, strict=True) for x, y in zip(u, v, strict=True))
    return ("same location" if diff <= tol else "different location"), round(diff, 4)


def inspect(doc, findings):
    @lru_cache(maxsize=6)
    def boxes(n):
        with closing(doc[n - 1]) as page:
            return get_digits(page)

    for f in findings:
        a, b = f["evidence"][:2]
        where, delta = compare(a, b, boxes)
        footer = False
        if "doi.org/" in a["quote"].lower() and where == "same location":
            footer = all(
                max(bx[3] for bx in boxes(v["page"])[v["locator"], v["quote"]])
                <= 0.1 * doc.get_page_size(v["page"] - 1)[1]
                for v in [a, b]
            )
        yield dict(
            finding=f["id"],
            equal=a["quote"] == b["quote"],
            same_page=a["page"] == b["page"],
            location=where,
            max_delta=delta,
            occurrences=f["details"]["occurrences"],
            doi_link="doi.org/" in a["quote"].lower(),
            footer=footer,
        )


def main():
    os.umask(0o077)
    setup()
    folder = OUT / "baseline"
    docs = {r["pdf"]["sha"][:14]: r["pdf"] for r in index().values()}
    rows = complete_baseline(folder, docs)
    stats = Counter()
    reasons = Counter()
    routed = 0
    with (folder / "geometry.jsonl").open("w") as out:
        for k, r in rows.items():
            found = [f for f in r.get("findings", []) if f["check_id"] == "numeric_rows"]
            if not found:
                continue
            signal.alarm(45)
            with pdfium.PdfDocument(file_for(docs[k])) as doc:
                hits = list(inspect(doc, found))
            signal.alarm(0)
            for h in hits:
                stats[h["same_page"], h["equal"], h["location"]] += 1
                if (
                    h["equal"]
                    and h["same_page"]
                    and h["location"] == "same location"
                    and h["occurrences"] == 2
                ):
                    h["inspect_layout"] = "coincident pair"
                elif (
                    h["equal"]
                    and not h["same_page"]
                    and h["doi_link"]
                    and h["footer"]
                    and h["location"] == "same location"
                ):
                    h["inspect_layout"] = "possible DOI footer"
                else:
                    h["inspect_layout"] = ""
                reasons[h["inspect_layout"]] += 1
            if all(h["inspect_layout"] for h in hits) and len(hits) == sum(
                c["flagged"] for c in r["checks"]
            ):
                routed += 1
            print(json.dumps(dict(id=k, hits=hits)), file=out)
    print("same page / equal normalized quote / all digit boxes within one point")
    for k, n in sorted(stats.items()):
        print(k, n)
    print("exhibits", sum(stats.values()), reasons)
    print("files with only these reasons across all rules and no additional flags", routed)


if __name__ == "__main__":
    main()
