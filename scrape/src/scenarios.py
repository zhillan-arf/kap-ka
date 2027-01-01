"""Capacity scenarios, decimal TB. Counts are sensitivities, not forecasts."""

import math
from statistics import mean

from corpus import OUT, lines


def main():
    docs = list(lines(OUT / "profile.jsonl"))
    pmc = [d for d in docs if d["lane"] == "pmc"]
    direct = [
        d
        for d in docs
        if d["lane"] == "ojs" and d["title"].casefold() not in ("front-matter", "back-matter")
    ]
    for p in (0, 0.1, 0.5, 1):

        def weighted(key, p=p):
            return p * mean(d[key] for d in pmc) + (1 - p) * mean(d[key] for d in direct)

        n = 3.5e12 / weighted("bytes_total")
        objs = math.ceil(n * (2 + p))
        print(
            "PMC share",
            p,
            "pdf records",
            round(n),
            "objects",
            objs,
            "pages",
            round(n * weighted("page_count")),
            "core hours",
            round(n * weighted("cpu") / 3600),
            "R2 first writes before allowance",
            math.ceil(objs / 1e6) * 4.5,
        )
    for mbps in (1, 5, 10, 25, 50):
        print(mbps, "MB/s", round(3.5e6 / mbps / 86400, 2), "days")
    for tb in (3.5, 4.55, 7.0):
        print(tb, "TB", "B2", f"{tb * 6.95:.3f}", "R2 Standard", f"{tb * 1000 * 0.0185:.3f}")


if __name__ == "__main__":
    main()
