"""Audit the service's deterministic PDF rules against archived, located observations."""

import json
import math
import os
import statistics
from collections import Counter
from functools import lru_cache

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from corpus import OUT, file_for, index, lines


def within(anchor, page, box, height, tol=0.6):
    if page != anchor["page"] or not anchor["box"]:
        return False
    x, bottom, end, top = anchor["box"]
    normal = [x, height - top, end, height - bottom]
    return max(abs(a - b) for a, b in zip(normal, box, strict=True)) < tol


def complete_baseline(folder, docs):
    rows = {}
    for r in lines(folder / "checks.jsonl"):
        k = r["sha"][:14]
        if k in rows or docs[k]["sha"] != r["sha"]:
            raise ValueError("unexpected PDF")
        rows[k] = r
    if docs.keys() != rows.keys():
        raise ValueError("incomplete benchmark")
    return rows


def overlap(rows, docs, placed):
    @lru_cache(maxsize=256)
    def height(k, p):
        with pdfium.PdfDocument(file_for(docs[k])) as doc:
            page = doc[p - 1]
            if page.get_rotation() != 0:
                raise ValueError("account for page rotation")
            return page.get_height()

    matches = []
    for g in placed:
        if g["cross"]:
            continue
        k = g["first"][0]
        source = rows[k]
        depths = []
        with pdfium.PdfDocument(file_for(docs[k])) as pdf:
            for _, p, w, h, _ in [g["first"], g["second"]]:
                page = pdf[p - 1]
                depths.append(
                    sorted(
                        im.level
                        for im in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=10)
                        if im.get_px_size() == (w, h)
                    )
                )
        found = []
        for finding in source.get("findings", []):
            if finding["check_id"] != "images":
                continue
            if all(
                any(within(a, p, box, height(k, p)) for a in finding["evidence"])
                for _, p, _, _, box in [g["first"], g["second"]]
            ):
                found.append(finding["id"])
        matches.append(
            dict(id=k, group=g["group"], status=source["status"], equivalent=found, size_levels=depths)
        )
    return matches


def main():
    os.umask(0o077)
    root = OUT / "baseline"
    docs = {o["pdf"]["sha"][:14]: o["pdf"] for o in index().values()}
    rows = complete_baseline(root, docs)
    timings = sorted(r["seconds"] for r in rows.values())
    print("attempts", len(rows), Counter(v["status"] for v in rows.values()))
    print(
        "median / p95 / max job s",
        statistics.median(timings),
        timings[math.ceil(0.95 * len(timings)) - 1],
        max(timings),
    )
    good = {k for k, r in rows.items() if r["status"] == "complete"}
    warnings = Counter(w for k in good for w in rows[k]["warnings"])
    print("with warnings", sum(bool(rows[k]["warnings"]) for k in good), warnings.most_common(6))
    oversize = {k for k, p in docs.items() if p["size"] > 20 * 1024**2}
    failed = {k for k, r in rows.items() if r["status"] == "extraction_limit"}
    print(
        "size >20MiB",
        len(oversize),
        "symmetric difference from extraction_limit",
        len(oversize ^ failed),
    )
    print("complete pages", sum(rows[k]["pages"] for k in good))
    ids = [c["id"] for c in next(v for v in rows.values() if v["status"] == "complete")["checks"]]
    stats = {}
    flagged = {}
    for name in ids:
        items = [(k, next(c for c in rows[k]["checks"] if c["id"] == name)) for k in good]
        flags = {k for k, c in items if c["flagged"]}
        flagged[name] = flags
        stats[name] = dict(
            eligible=sum(c["tested"] > 0 for k, c in items),
            tested=sum(c["tested"] for k, c in items),
            skipped=sum(c["skipped"] for k, c in items),
            flags=sum(c["flagged"] for k, c in items),
            papers=len(flags),
        )
        print(name, stats[name])
    numeric = set().union(
        *(
            flagged[i]
            for i in ("proportions", "integer_means", "integer_sd", "statistics", "confidence_intervals")
        )
    )
    original = {r["id"] for r in lines(OUT / "leads.jsonl")}
    print(
        "any",
        len(set.union(*flagged.values())),
        "any first 5 numeric",
        len(numeric),
        "overlap with trial numbers by file",
        len(numeric & original),
        "untested on original",
        len(original - good),
    )
    print(
        "only repeated rows",
        len(
            flagged["numeric_rows"] - set.union(*(v for k, v in flagged.items() if k != "numeric_rows"))
        ),
    )
    print("emitted evidence", sum(len(rows[k]["findings"]) for k in good))
    evidence = [f for k in good for f in rows[k]["findings"] if f["check_id"] == "numeric_rows"]
    print(
        "row exhibits",
        len(evidence),
        "first two verbatim",
        sum(f["evidence"][0]["quote"] == f["evidence"][1]["quote"] for f in evidence),
    )
    placed = overlap(rows, docs, lines(OUT / "visible.jsonl"))
    print(
        "same-document representatives",
        len(placed),
        "equivalent anchors",
        sum(bool(m["equivalent"]) for m in placed),
        "unavailable",
        sum(m["status"] != "complete" for m in placed),
    )
    print("cases, check for the specific evidence not merely document overlap")
    for paper in json.loads((OUT / "desk.json").read_bytes()):
        k = paper["pdf_sha256"][:14]
        print(
            paper["ticket"],
            rows[k]["status"],
            [f["check_id"] for f in rows[k].get("findings", [])],
            "matched placements",
            [m["group"] for m in placed if m["id"] == k and m["equivalent"]],
        )
    (root / "summary.json").write_text(
        json.dumps(dict(by_rule=stats, representatives=placed), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
