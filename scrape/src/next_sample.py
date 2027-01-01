"""Reproducible planning sample only. No automatic URL access."""

import csv
import hashlib
from pathlib import Path

OPS = Path(__file__).resolve().parents[2] / "handoff"
SEED = "kap-ka-coverage-20261231"


def order(key):
    return hashlib.sha256((SEED + "|" + key).encode()).hexdigest()


def main():
    source = OPS / "docs/JOURNAL_CATALOG.csv"
    with source.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    dest = OPS / "planning/NEXT_SAMPLE.csv"
    seen = set()
    with dest.open("w") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(
            [
                "rank",
                "prior_count_group",
                "eligible_hosts_remaining",
                "draw",
                "host",
                "catalogue_row_including_header",
                "issn",
                "review_before_access",
            ]
        )
        for rank in ["S1", "S2", "S3", "S4", "S5", "S6"]:
            for prior in [False, True]:
                hosts = {}
                for i, d in enumerate(rows, 2):
                    h = d["host"].lower().strip()
                    if (
                        h
                        and h != "-"
                        and h not in seen
                        and d["rank_or_source"] == rank
                        and (int(d["pdf_count"] or 0) > 0) == prior
                    ):
                        hosts.setdefault(h, []).append((i, d))
                salt = f"{rank}|{prior}|"
                sample = sorted(hosts, key=lambda h: order(salt + h))[:5]
                if len(sample) < 5:
                    raise ValueError("insufficient hosts")
                for draw, h in enumerate(sample, 1):
                    num, d = min(hosts[h], key=lambda pair: order(salt + h + "|" + str(pair[0])))
                    seen.add(h)
                    writer.writerow(
                        [
                            rank,
                            "positive" if prior else "unknown",
                            len(hosts),
                            draw,
                            h,
                            num,
                            d["issn"],
                            "policy + alias + rights",
                        ]
                    )
    print(len(seen), "distinct host strings. Source", hashlib.sha256(source.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
