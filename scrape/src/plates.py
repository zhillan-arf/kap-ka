"""Render the labelled source pages associated with each image candidate."""

import os
import signal

import pymupdf as fitz
from PIL import Image, ImageDraw

from corpus import OUT, file_for, index, lines
from profile_docs import setup


def main():
    os.umask(0o077)
    setup()
    dest = OUT / "exhibits"
    dest.mkdir(exist_ok=True)
    rows = {d["pdf"]["sha"][:14]: d["pdf"] for d in index().values()}
    best = list(lines(OUT / "visible.jsonl"))
    for start in range(0, len(best), 6):
        tile = Image.new("RGB", (1250, 3 * 380), "#ededee")
        draw = ImageDraw.Draw(tile)
        for i, g in enumerate(best[start : start + 6]):
            for side, member in enumerate(("first", "second")):
                key, n, w, h, box = g[member]
                signal.alarm(30)
                with fitz.open(file_for(rows[key]), filetype="pdf") as pdf:
                    p = pdf[n - 1]
                    rect = fitz.Rect(box)
                    crop = fitz.Rect(rect.x0 - 15, rect.y0 - 15, rect.x1 + 15, rect.y1 + 42) & p.rect
                    z = min(300 / crop.width, 335 / crop.height)
                    pix = p.get_pixmap(matrix=fitz.Matrix(z, z), clip=crop, alpha=False, annots=False)
                    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    left = (i % 2) * 625 + side * 308 + 5
                    top = (i // 2) * 380
                    draw.text((left, top + 4), f"{g['group']}  {key}  p{n}", fill="#181818")
                    tile.paste(im, (left, top + 24))
                signal.alarm(0)
        tile.save(dest / f"grid-{start}.png")


if __name__ == "__main__":
    main()
