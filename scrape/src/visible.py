"""Does a repeated embedded PDF image actually render twice?"""

import itertools
import json
import os
import signal
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pymupdf as fitz
from PIL import Image

from corpus import OUT, file_for, index, lines
from profile_docs import setup


def compare_clip(arr1, arr2):
    x = np.asarray(arr1, dtype=float)
    y = np.asarray(arr2, dtype=float)
    x -= x.mean()
    y -= y.mean()
    if min(x.std(), y.std()) < 12:
        return None
    return float((x * y).mean() / (x.std() * y.std()))


def render(task):
    key, doc, places = task
    results = {}
    with fitz.open(file_for(doc), filetype="pdf") as pdf:
        signal.alarm(90)
        try:
            for p in places:
                i, n, w, h, box = p
                page = pdf[n - 1]
                rect = fitz.Rect(box)
                visible = rect & page.rect
                if rect.is_empty or visible.get_area() < rect.get_area() * 0.98:
                    results[i] = "clipped"
                    continue
                if min(rect.width, rect.height) < 45 or rect.get_area() < 6000:
                    results[i] = "small"
                    continue
                z = 256 / max(rect.width, rect.height)
                pix = page.get_pixmap(
                    matrix=fitz.Matrix(z, z),
                    colorspace=fitz.csGRAY,
                    alpha=False,
                    annots=False,
                    clip=rect,
                )
                image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
                a = np.asarray(image.resize((96, 96), Image.Resampling.BILINEAR))[3:-3, 3:-3]
                results[i] = a
        finally:
            signal.alarm(0)
    return results


def main():
    os.umask(0o077)
    rows = {d["pdf"]["sha"][:14]: d["pdf"] for d in index().values()}
    groups = [r for r in lines(OUT / "matches.jsonl") if r["kind"] == "image"]
    ids = defaultdict(list)
    num = 0
    for g in groups:
        for v in g["members"]:
            ids[v[0]].append([num, *v[1:]])
            v.append(num)
            num += 1
    print("groups", len(groups), "pdfs", len(ids), "placed", num)
    rendered = {}
    with ProcessPoolExecutor(5, initializer=setup) as pool:
        for result in pool.map(render, [(k, rows[k], v) for k, v in ids.items()], chunksize=4):
            rendered.update(result)
    counts = Counter()
    print("placement exclusions", Counter(v for v in rendered.values() if isinstance(v, str)))
    with (OUT / "visible.jsonl").open("w") as out:
        for i, g in enumerate(groups):
            best = None
            for a, b in itertools.combinations(g["members"], 2):
                x, y = rendered[a[-1]], rendered[b[-1]]
                if isinstance(x, str) or isinstance(y, str):
                    counts["clipped/small"] += 1
                    continue
                if a[:2] == b[:2] and fitz.Rect(a[4]).intersects(fitz.Rect(b[4])):
                    counts["overlap"] += 1
                    continue
                r = compare_clip(x, y)
                if r is None:
                    counts["flat"] += 1
                elif r < 0.97:
                    counts["low concordance"] += 1
                else:
                    counts["similar"] += 1
                    if not best or r > best["ncc"]:
                        best = dict(
                            group=i,
                            ncc=r,
                            first=a[:-1],
                            second=b[:-1],
                            cross=a[0] != b[0],
                            members=len(g["members"]),
                        )
            if best:
                print(json.dumps(best), file=out)
    print("pairs", counts)
    print(
        "groups with match by best pair cross-paper",
        Counter(m["cross"] for m in lines(OUT / "visible.jsonl")),
    )


if __name__ == "__main__":
    main()
