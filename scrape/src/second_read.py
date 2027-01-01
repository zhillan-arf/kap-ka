"""Independent PDFium rendering of selected published pages for desk review."""

import hashlib
import os
import sys
from collections import defaultdict

import numpy as np
import pypdfium2 as pdfium
from PIL import Image

from corpus import OUT, file_for, index, lines
from evidence import resolve


def extract(prefix, nums, docs, clips, scale=1.75):
    dest = OUT / "exhibits"
    dest.mkdir(exist_ok=True)
    r = resolve(prefix, docs)["pdf"]
    path = file_for(r)
    if hashlib.sha256(path.read_bytes()).hexdigest() != r["sha"]:
        raise ValueError("file changed")
    with pdfium.PdfDocument(path) as doc:
        for n in nums:
            page = doc[n - 1]
            if page.get_width() * page.get_height() * scale**2 > 12_000_000:
                raise ValueError("large page")
            im = page.render(scale=scale, draw_annots=False).to_pil().convert("RGB")
            im.save(dest / f"{prefix}-p{n}-pdfium.png")
            (dest / f"{prefix}-p{n}-pdfium.txt").write_text(page.get_textpage().get_text_bounded())
            for group, bbox in clips.get((prefix, n), []):
                x, y, u, v = (round(c * scale) for c in bbox)
                part = im.crop((x, y, u, v)).convert("L").resize((160, 160), Image.Resampling.LANCZOS)
                yield group, np.array(part, dtype=float)[8:-8, 8:-8]


def main():
    os.umask(0o077)
    docs = index()
    clips = defaultdict(list)
    for h in lines(OUT / "visible.jsonl"):
        for key in ("first", "second"):
            prefix, n, w, hgt, bbox = h[key]
            clips[prefix, n].append((h["group"], bbox))
    groups = defaultdict(list)
    for spec in sys.argv[1:]:
        prefix, nums = spec.split(":")
        for group, arr in extract(prefix, list(map(int, nums.split(","))), docs, clips):
            groups[group].append(arr)
    for group, pair in groups.items():
        if len(pair) == 2:
            print(
                group,
                "PDFium 144x144 centre correlation",
                np.corrcoef(pair[0].flatten(), pair[1].flatten())[0, 1],
            )


if __name__ == "__main__":
    main()
