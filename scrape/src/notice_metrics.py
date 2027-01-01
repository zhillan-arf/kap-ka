"""Count notice links and opportunities. Match an article separately from matching an issue."""

import csv
import json
import os
import re
from collections import Counter

from corpus import OUT, index, lines
from notice_audit import targets


def main():
    os.umask(0o077)
    folder = OUT / "status"
    docs = index()
    parent = {ref: roles["pdf"]["sha"][:14] for ref, roles in docs.items()}
    receipts = list(lines(folder / "receipts.jsonl"))
    links = list(targets())
    if links != [{k: r[k] for k in ("ref", "notice", "kind")} for r in receipts]:
        raise ValueError("changed references")
    epmc = json.loads((OUT / "notices/status-epmc.json").read_bytes())
    metadata = {r["pmcid"]: r for r in epmc["results"]}
    saved = {r["notice"] for r in receipts if r["state"] == "saved"}
    with (folder / "labels.csv").open() as f:
        labels = {row["notice"]: row["scope"] for row in csv.DictReader(f)}
    if saved != set(labels) or set(metadata) != {r["notice"] for r in receipts}:
        raise ValueError("incomplete labels or metadata")
    print("links, papers", len(links), len({v["ref"] for v in links}), Counter(r["kind"] for r in links))
    print(
        "saved",
        len(saved),
        len({v["ref"] for v in links if v["notice"] in saved}),
        Counter(labels.values()),
    )
    print(
        "excluded",
        Counter(
            (v["state"], metadata[v["notice"]].get("isOpenAccess"), metadata[v["notice"]].get("license"))
            for v in receipts
            if v["notice"] not in saved
        ),
    )
    print(
        "notice types",
        Counter(
            tuple(t for t in r["pubTypeList"]["pubType"] if t in ("correction", "expression-of-concern"))
            for r in metadata.values()
        ),
    )
    print(
        "requests and received body bytes",
        sum(len(v["requests"]) for v in receipts),
        sum(req.get("bytes", 0) for v in receipts for req in v["requests"]),
        epmc["bytes"],
    )
    raw = list(lines(OUT / "leads.jsonl"))
    lead_counts = Counter(r["id"] for r in raw)
    visible = list(lines(OUT / "visible.jsonl"))
    rendered = {g[side][0] for g in visible for side in ("first", "second")}
    outputs = []
    for row in receipts:
        ref, key = row["ref"], row["notice"]
        k = parent[ref]
        outputs.append(
            dict(
                notice=key,
                id=k,
                scope=labels.get(key, "unavailable"),
                leads=lead_counts[k],
                visible=k in rendered,
            )
        )
    (folder / "overlap.json").write_text(json.dumps(outputs, indent=2) + "\n")
    for name, group in [("all", outputs), ("read", [r for r in outputs if r["scope"] != "unavailable"])]:
        print(
            name,
            "numeric leads by distinct original",
            {p: lead_counts[p] for p in sorted({v["id"] for v in group}) if lead_counts[p]},
            "image representatives",
            sum(r["visible"] for r in group),
        )
    docs_profile = list(lines(OUT / "profile.jsonl"))
    for name, pattern in {
        "cancer": "cancer|carcinoma|oncolog|neoplasm|tumou?r",
        "alzheimer": "alzheimer",
    }.items():
        papers = [d for d in docs_profile if d["lane"] == "pmc" and re.search(pattern, d["title"], re.I)]
        ids = {d["sha"][:14] for d in papers}
        print(
            name,
            len(ids),
            "tables, articles",
            sum(d["structured"] for d in papers),
            sum(bool(d["structured"]) for d in papers),
            "figures, articles",
            sum(d["figures"] for d in papers),
            sum(bool(d["figures"]) for d in papers),
            "numeric raw, articles",
            sum(lead_counts[k] for k in ids),
            len(ids & set(lead_counts)),
            "visible groups",
            sum(bool(ids & {g["first"][0], g["second"][0]}) for g in visible),
            "articles with notices",
            len(ids & {v["id"] for v in outputs}),
        )


if __name__ == "__main__":
    main()
