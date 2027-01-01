"""Describe which parts of the frozen search frame reached the final archive."""

import hashlib
import json
from collections import Counter

from corpus import DATA, lines


def main():
    search = DATA / "discovery"
    frame = {
        r["pmcid"]: r
        for path in sorted(search.glob("epmc-*.json"))
        for r in json.loads(path.read_bytes())["resultList"]["result"]
        if r.get("pmcid") and "abstract" not in r.get("pubType", "").lower()
    }
    results = {r["ref"]: r["state"] for r in lines(DATA / "pmc-result.jsonl")}
    ordered = sorted(frame, key=lambda ref: hashlib.sha256(("kapka1:" + ref).encode()).hexdigest())
    selected = {p for p, s in results.items() if s == "stored"}
    if set(ordered[: len(results)]) != set(results):
        raise ValueError("request set is not the expected prefix")
    for year in sorted({r["firstPublicationDate"][:4] for r in frame.values()}):
        items = {k for k, r in frame.items() if r["firstPublicationDate"][:4] == year}
        print(year, len(items), len(items & results.keys()), len(items & selected))
    for name, ids in [("frame", frame.keys()), ("attempted", results.keys()), ("saved", selected)]:
        print(
            name,
            "supp flag",
            sum(frame[i].get("hasSuppl") == "Y" for i in ids),
            "of",
            len(ids),
            "pubYear missing",
            sum("pubYear" not in frame[i] for i in ids),
            "year≠date (known)",
            sum(
                frame[i]["pubYear"] != frame[i]["firstPublicationDate"][:4]
                for i in ids
                if "pubYear" in frame[i]
            ),
        )
    print(
        "selected distinct PMIDs",
        len({frame[i]["id"] for i in selected if frame[i].get("source") == "MED"}),
    )
    print("PMC article types", Counter(r for r in results.values() if r.startswith("type ")))


if __name__ == "__main__":
    main()
