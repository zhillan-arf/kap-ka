"""Quantify layout triage at two render resolutions. No automatic suppression."""

import csv
import json
import os
import re
from collections import Counter

from baseline_stats import complete_baseline
from corpus import OUT, index, lines, read_pdf


def digits(s):
    return re.sub("[^0-9]", "", s)


def corroborate(a, b, pages, pair):
    x, y = digits(a["quote"]), digits(b["quote"])
    if x != y or len(x) < 12:
        return "not comparable"
    na, nb = pages[a["page"] - 1].count(x), pages[b["page"] - 1].count(x)
    if a["page"] == b["page"]:
        return "same page " + ("absent" if na == 0 else "once" if na == 1 else "multiple")
    nx, ny = (na, nb) if pair[0] == "changed" else (nb, na)
    if nx > 0 and ny == 0:
        return "only on changed page"
    if ny > 0 and nx == 0:
        return "only on unchanged page"
    return "both pages" if nx else "neither page"


def main():
    os.umask(0o077)
    folder = OUT / "baseline"
    docs = {r["pdf"]["sha"][:14]: r["pdf"] for r in index().values()}
    rows = complete_baseline(folder, docs)
    expected = {
        k for k, r in rows.items() if any(f["check_id"] == "numeric_rows" for f in r.get("findings", []))
    }

    def read(scale):
        records = list(lines(folder / f"pixels-{scale}.jsonl"))
        result = {r["id"]: r for r in records}
        if set(result) != expected or len(result) != len(records):
            raise ValueError("pixel study missing files")
        return result

    low, high = read("1.5"), read("2.0")
    routes = Counter()
    confirm = Counter()
    changed = Counter()
    all_layout = set()
    conservative = set()
    prior = {r["id"] for r in lines(OUT / "leads.jsonl")}
    prior.update(g[s][0] for g in lines(OUT / "visible.jsonl") for s in ("first", "second"))
    reached = Counter()
    with (folder / "routing.jsonl").open("w") as f:
        for k in sorted(expected):
            row = rows[k]
            pages = [digits(p) for p in read_pdf(docs[k])["pages"]]
            hits = {h["id"]: h for h in row["findings"] if h["check_id"] == "numeric_rows"}
            file_routes = {}
            if hits.keys() != low[k]["states"].keys() or hits.keys() != high[k]["states"].keys():
                raise ValueError("different finding IDs")
            for name, h in hits.items():
                lower, upper = low[k]["states"][name], high[k]["states"][name]
                if lower != upper:
                    changed[str((lower, upper))] += 1
                    reason = "resolution difference"
                elif low[k]["routes"][name] != high[k]["routes"][name]:
                    raise ValueError("inconsistent routing")
                else:
                    reason = low[k]["routes"][name]
                routes[reason] += 1
                extra = ""
                if reason == "one object set has no effect":
                    extra = corroborate(*h["evidence"][:2], pages, lower)
                    confirm[extra] += 1
                doi = (docs[k].get("doi") or "").lower()
                own_doi = bool(doi) and all(
                    "doi.org/" + doi in a["quote"].lower() for a in h["evidence"]
                )
                corroborated = extra in {"same page once", "only on changed page"} or (
                    reason == "possible DOI footer" and own_doi
                )
                file_routes[name] = {"route": reason, "crosscheck": extra, "corroborated": corroborated}
            total = sum(c["flagged"] for c in row["checks"])
            if len(file_routes) == total and all(
                d["route"] not in ["", "resolution difference"] for d in file_routes.values()
            ):
                all_layout.add(k)
                reached[docs[k]["lane"]] += 1
                if all(d["corroborated"] for d in file_routes.values()):
                    conservative.add(k)
            print(
                json.dumps(
                    dict(
                        id=k,
                        layout_only=k in all_layout,
                        corroborated=k in conservative,
                        prior_alert=k in prior,
                        findings=file_routes,
                    )
                ),
                file=f,
            )
    print(
        "papers",
        len(expected),
        "exhibits",
        sum(routes.values()),
        "unstable",
        sum(changed.values()),
        changed,
    )
    print("routes", routes)
    print("MuPDF ordered digits", confirm)
    print("only layout", len(all_layout), reached)
    print(
        "corroborated",
        len(conservative),
        "other trial numeric or visible alerts",
        len(conservative & prior),
        "separate layout review",
        len(conservative - prior),
    )
    sample = folder / "spot"
    labels = sample / "labels.csv"
    if labels.exists():
        with labels.open() as f:
            observed = list(csv.DictReader(f))
        if [r["sample"] for r in observed] != [
            r["sample"] for r in json.loads((sample / "selection.json").read_text())
        ]:
            raise ValueError("spot sample changed")
        print("visual spot checks", Counter(r["appearance"] for r in observed))


if __name__ == "__main__":
    main()
