"""Check whether hiding a PDF line's digit-bearing objects changes the rendered page.

All changes are temporary, inside the read-only PDFium session. Never save a document.
An unchanged bitmap is a layout lead. It cannot adjudicate the text by itself.
"""

import ctypes
import hashlib
import json
import os
import signal
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing

import pypdfium2 as pdfium
import pypdfium2.raw as api

from baseline_stats import complete_baseline
from corpus import OUT, file_for, index, lines
from profile_docs import setup
from row_geometry import anchored_lines


def pixels(page, scale):
    with closing(page.render(scale=scale, draw_annots=False)) as im:
        return hashlib.sha256(im.buffer).digest()


def toggle(page, tp, indices, original, scale):
    objects = {}
    for j in indices:
        item = api.FPDFText_GetTextObject(tp, j)
        active = ctypes.c_int()
        if not item or not api.FPDFPageObj_GetIsActive(item, active) or not active.value:
            return "unavailable"
        objects[ctypes.addressof(item.contents)] = item
    if not objects:
        return "unavailable"
    changed = []
    try:
        for obj in objects.values():
            if not api.FPDFPageObj_SetIsActive(obj, False):
                return "unavailable"
            changed.append(obj)
        altered = pixels(page, scale)
    finally:
        for obj in changed:
            if not api.FPDFPageObj_SetIsActive(obj, True):
                raise ValueError("reactivation failed")
        if pixels(page, scale) != original:
            raise ValueError("unstable render")
    return "unchanged" if altered == original else "changed"


def check_page(page, keys, scale=1.5):
    if page.get_width() * page.get_height() * scale * scale > 6_000_000:
        return {}
    with closing(page.get_textpage()) as tp:
        mapping = dict(anchored_lines(tp))
        original = pixels(page, scale)
        return {key: toggle(page, tp, mapping[key], original, scale) for key in keys if key in mapping}


def job(args):
    row, findings, scale = args
    dest = defaultdict(dict)
    for f in findings:
        for a in f["evidence"][:2]:
            dest[a["page"]][a["locator"], a["quote"]] = "unmapped"
    signal.alarm(100)
    try:
        with pdfium.PdfDocument(file_for(row)) as pdf:
            for n, keys in dest.items():
                with closing(pdf[n - 1]) as page:
                    keys.update(check_page(page, keys, scale))
    finally:
        signal.alarm(0)
    records = {}
    for f in findings:
        records[f["id"]] = [dest[a["page"]][a["locator"], a["quote"]] for a in f["evidence"][:2]]
    return row["sha"][:14], records


def main():
    os.umask(0o077)
    folder = OUT / "baseline"
    docs = {r["pdf"]["sha"][:14]: r["pdf"] for r in index().values()}
    rows = complete_baseline(folder, docs)
    geometry = {r["id"]: {h["finding"]: h for h in r["hits"]} for r in lines(folder / "geometry.jsonl")}
    jobs = []
    scale = 1.5 if len(sys.argv) == 1 else float(sys.argv[1])
    if scale not in (1.5, 2.0):
        raise ValueError("unsupported render scale")
    for k, r in rows.items():
        found = [f for f in r.get("findings", []) if f["check_id"] == "numeric_rows"]
        if found:
            jobs.append((docs[k], found, scale))
    if len(sys.argv) > 2:
        jobs = jobs[: int(sys.argv[2])]
        output = folder / "sample.jsonl"
    else:
        output = folder / f"pixels-{scale}.jsonl"
    stats = Counter()
    reasons = Counter()
    routed = 0
    with output.open("w") as f, ProcessPoolExecutor(max_workers=5, initializer=setup) as pool:
        for k, pairs in pool.map(job, jobs):
            routes = {}
            for name, pair in pairs.items():
                stats[tuple(sorted(pair))] += 1
                geo = geometry[k][name]
                if geo["inspect_layout"]:
                    disposition = geo["inspect_layout"]
                elif geo["occurrences"] == 2 and sorted(pair) == ["changed", "unchanged"]:
                    disposition = "one object set has no effect"
                else:
                    disposition = ""
                routes[name] = disposition
                reasons[disposition] += 1
            only = all(routes.values()) and len(routes) == sum(c["flagged"] for c in rows[k]["checks"])
            routed += only
            print(json.dumps(dict(id=k, states=pairs, routes=routes, only_layout=only)), file=f)
    print("scale", scale, "papers", len(jobs), "exhibits", sum(stats.values()))
    print(stats)
    print(reasons)
    print("only layout review and no other group", routed)


if __name__ == "__main__":
    main()
