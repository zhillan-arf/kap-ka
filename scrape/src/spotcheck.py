"""Private, reproducible check of highlighted PDF regions at printed-page coordinates."""

import hashlib
import json
import os
import signal

import pymupdf as fitz
from PIL import Image, ImageDraw

from baseline_stats import complete_baseline
from corpus import OUT, file_for, index
from profile_docs import setup


def select(rows, rule, limit):
    """Draw unique papers independently of completion time, looking only at the first hit."""
    eligible = []
    for row in rows.values():
        candidates = (f for f in row.get("findings", []) if f["check_id"] == rule)
        if (hit := next(candidates, None)) is not None:
            rank = hashlib.sha256(f"spot1:{rule}:{row['sha']}".encode()).hexdigest()
            eligible.append((rank, row["sha"], hit))
    return sorted(eligible)[:limit]


def part(page, bbox):
    # The PDFium rule reports native PDF coordinates. Compare them on the other renderer.
    target = fitz.Rect(bbox) * page.transformation_matrix
    if page.rotation != 0:
        raise ValueError("check rotation manually before rendering")
    box = (target + (-24, -22, 24, 28)) & page.rect
    if not box.is_valid or box.is_empty:
        raise ValueError("anchor off page")
    zoom = min(420 / box.width, 235 / box.height, 4)
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=box, alpha=False, annots=False)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    # Only the private contact sheet is annotated. Keep originals and review crops intact.
    coords = (target * fitz.Matrix(zoom, zoom)) - (pix.x, pix.y, pix.x, pix.y)
    ImageDraw.Draw(im).rectangle(list(coords + (-2, -2, 2, 2)), outline="#e34270", width=1)
    return im


def stroke_color(page, bbox):
    """Try to identify the path by its bounds, to distinguish a common comparator."""
    target = fitz.Rect(bbox) * page.transformation_matrix
    return [
        dict(stroke=d["color"], segments=len(d["items"]))
        for d in page.get_drawings()
        if d["type"] == "s"
        and len(d["items"]) >= 11
        and max(abs(x - y) for x, y in zip(d["rect"], target, strict=True)) < 0.5
    ]


def sheets(folder, docs, rule, cases):
    records = []
    for serial, (_, sha, hit) in enumerate(cases):
        i = serial % 5
        if not i:
            tile = Image.new("RGB", (890, 265 * min(5, len(cases) - serial)), "#eef0f2")
            draw = ImageDraw.Draw(tile)
        row = docs[sha[:14]]
        label = f"{rule}-{serial + 1:02}"
        anchors = hit["evidence"][:2]
        if len(anchors) != 2:
            raise ValueError("not a pair")
        records.append(dict(sample=label, sha=sha, hit=hit["id"], anchors=anchors))
        signal.alarm(45)
        with fitz.open(file_for(row), filetype="pdf") as doc:
            for side, anchor in enumerate(anchors):
                n = anchor["page"]
                im = part(doc[n - 1], anchor["box"])
                if rule == "traces":
                    records[-1].setdefault("paths", []).append(stroke_color(doc[n - 1], anchor["box"]))
                x, y = 10 + 445 * side, 265 * i
                draw.text((x, y + 3), f"{label}   p{n}    {side + 1}/2", fill="#121918")
                tile.paste(im, (x, y + 22))
        signal.alarm(0)
        if i == 4 or serial == len(cases) - 1:
            tile.save(folder / f"{rule}-{serial + 1 - i:02}.png")
    return records


def main():
    os.umask(0o077)
    setup()
    folder = OUT / "baseline"
    docs = {r["pdf"]["sha"][:14]: r["pdf"] for r in index().values()}
    rows = complete_baseline(folder, docs)
    review = folder / "spot"
    review.mkdir(exist_ok=True)
    records = []
    for rule, limit in [("regions", 25), ("traces", 5), ("images", 15)]:
        chosen = select(rows, rule, limit)
        print(rule, len(chosen), flush=True)
        records.extend(sheets(review, docs, rule, chosen))
    (review / "selection.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    main()
