"""Compare two private runs, ignoring execution timings and gzip envelope metadata."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

from corpus import lines


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def without_timing(record):
    return {k: v for k, v in record.items() if k != "cpu"}


def compare(base, other):
    if base.resolve() == other.resolve():
        raise ValueError("use a new output directory")
    expected = set()
    total = 0
    for a, b in zip(lines(base / "profile.jsonl"), lines(other / "profile.jsonl"), strict=True):
        if without_timing(a) != without_timing(b):
            raise ValueError("profile differs " + a["sha"])
        name = Path("pages") / (a["sha"] + ".json.gz")
        expected.add(name)
        with gzip.open(base / name) as old, gzip.open(other / name) as new:
            if without_timing(json.load(old)) != without_timing(json.load(new)):
                raise ValueError("page contents differ " + a["sha"])
        total += a["page_count"]
    for root in (base, other):
        if not expected or {p.relative_to(root) for p in (root / "pages").glob("*.json.gz")} != expected:
            raise ValueError("cache inventory differs")
    print("Equal profiles and native data apart from timings", len(expected), "PDFs", total, "pages")
    for name in (
        "matches.jsonl",
        "leads.jsonl",
        "visible.jsonl",
        "stat_checks.jsonl",
        "media.json",
        "cohorts.json",
        "rights.jsonl",
        "concordance.json",
        "frame.txt",
    ):
        signature = digest(base / name)
        if signature != digest(other / name):
            raise ValueError("different " + name)
        print(name, signature, "OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    compare(args.first, args.second)
