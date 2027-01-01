"""Prepare local first-read materials without prior answers. Requires a private selection spec."""

import json
import os
import re
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

from corpus import OUT, file_for, index, lines
from evidence import resolve
from replay import require, sha_file


def crop(source, coord):
    x, y, u, v = coord
    require(0 <= x < u <= source.width and 0 <= y < v <= source.height, "crop out of bounds")
    return source.crop(coord)


def packet(item, docs, sources, folder):
    code = item["code"]
    require(re.fullmatch("[A-F0-9]{8}", code), "bad packet name")
    target = folder / code
    target.mkdir(mode=0o700, exist_ok=True)
    article = resolve(item["parent"], docs)
    pdf = file_for(article["pdf"])
    require(sha_file(pdf) == item["parent"], "source changed")
    md = [
        f"# Independent first read · {code}",
        "Private internal review. Keep the evidence with its custodian. No contact or distribution.",
        "## Question",
        item["question"],
        "## Evidence",
        "These are extracts. Ask the custodian for additional context, including original versions, before drawing any conclusion. Record any identifying details you notice. Do not use them to infer correctness.",
    ]
    receipts = []
    scale = 2
    with pdfium.PdfDocument(pdf) as doc:
        for i, (label, page, box) in enumerate(item["extracts"], 1):
            if isinstance(page, int):
                ref = doc[page - 1]
                require(ref.get_width() * ref.get_height() * scale**2 < 12_000_000, "large page")
                source = ref.render(scale=scale, draw_annots=False).to_pil().convert("RGB")
                image = crop(source, tuple(round(x * scale) for x in box))
                src = article["pdf"]["sha"]
            else:
                require(Path(page).name == page and page in sources, "unknown asset")
                src = sources[page]["sha256"]
                path = OUT / "checks" / page
                require(sha_file(path) == src, "companion file changed")
                with Image.open(path) as jpg:
                    image = jpg.convert("RGB")
            image.info.clear()
            file = target / f"e{i}.png"
            image.save(file)
            receipts.append(
                dict(code=code, image=file.name, sha256=sha_file(file), parent=src, page=page, box=box)
            )
            md.extend([f"### E{i} · {label}", f"![{label}]({file.name})"])
    md.extend(
        [
            "## Record an independent answer",
            "Use a fresh private record. Give your reviewer code, time, conflicts, version access and any unblinding. Record observations with exhibit IDs before interpreting them. Include your own calculation or check, one control, the strongest alternative and the smallest additional item that could resolve uncertainty.",
            "Separate observation status (substantiated in these materials, explained, unresolved or untestable) from impact (none, local, central or unknown). Identify which claim could change. Abstain if needed. Do not infer intent. Record UTC completion and minutes spent before reading anyone else’s answer.",
        ]
    )
    readme = target / "READ.md"
    readme.write_text("\n\n".join(md) + "\n")
    require(
        set(p.name for p in target.iterdir()) == {readme.name, *(r["image"] for r in receipts)},
        "unexpected packet files",
    )
    return dict(code=code, form=sha_file(readme), evidence=receipts)


def main():
    os.umask(0o077)
    docs = index()
    specs = json.loads((OUT / "reader-spec.json").read_text())
    sources = {r["file"]: r for r in lines(OUT / "checks" / "sources.jsonl")}
    dest = OUT / "readers"
    dest.mkdir(mode=0o700, exist_ok=True)
    require(len({p["code"] for p in specs}) == len(specs), "duplicate packet code")
    receipts = [packet(item, docs, sources, dest) for item in sorted(specs, key=lambda x: x["code"])]
    (OUT / "reader-receipts.json").write_text(json.dumps(receipts, indent=2) + "\n")
    print(len(receipts), "first-read packets", sum(len(r["evidence"]) for r in receipts), "exhibits")


if __name__ == "__main__":
    main()
