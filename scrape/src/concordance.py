"""Estimate native-text coverage for decimal tokens in JATS. No cell alignment inferred."""

import json
import os
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from corpus import OUT, index, jats, read_pdf, text

DECIMALS = re.compile(r"(?<![\d.])\d{1,7}\.\d{1,6}(?!\d)")


def compare(item):
    ref, rows = item
    root = jats(rows)
    cells = root.xpath(".//table-wrap//table//tbody//td")
    numbers = Counter(x for c in cells for x in DECIMALS.findall(text(c)))
    native = Counter(x for page in read_pdf(rows["pdf"])["pages"] for x in DECIMALS.findall(page))
    # Compare as multisets. Values found anywhere in the PDF may also be prose or references.
    return ref, sum(numbers.values()), sum((numbers & native).values())


def main():
    os.umask(0o077)
    with ProcessPoolExecutor(5) as pool:
        results = list(
            pool.map(compare, [(k, r) for k, r in index().items() if "xml" in r], chunksize=20)
        )
    (OUT / "concordance.json").write_text(json.dumps(results))
    for n in (1, 20, 100):
        part = [(a, b) for _, a, b in results if a >= n]
        ratios = sorted(b / a for a, b in part)
        print(
            n,
            "records",
            len(part),
            "jats tokens",
            sum(a for a, b in part),
            "matched",
            sum(b for a, b in part),
            "p10 p50 p90",
            *[ratios[int((len(ratios) - 1) * q)] for q in [0.1, 0.5, 0.9]],
            "complete",
            sum(x == 1 for x in ratios),
            "under90",
            sum(x < 0.9 for x in ratios),
        )


if __name__ == "__main__":
    main()
