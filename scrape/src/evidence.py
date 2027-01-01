"""Local evidence viewer. Resolve a single digest prefix and preserve PDF page numbers."""

import argparse
import json
import os
import re

from corpus import OUT, file_for, index, jats, read_pdf, text


def resolve(prefix, docs):
    if not re.fullmatch(r"[0-9a-f]{12,64}", prefix):
        raise ValueError("supply a PDF SHA-256 prefix")
    hits = [rows for rows in docs.values() if rows["pdf"]["sha"].startswith(prefix)]
    if len(hits) != 1:
        raise ValueError("missing or ambiguous PDF")
    return hits[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix")
    parser.add_argument("--metadata", action="store_true")
    parser.add_argument("--page", type=int)
    parser.add_argument("--search", help="regular expression against native PDF text")
    parser.add_argument("--table", type=int, help="1-based JATS table-wrap position")
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--clip", type=float, nargs=4, metavar=("X0", "Y0", "X1", "Y1"))
    parser.add_argument("--scale", type=float, default=1.5)
    args = parser.parse_args()
    os.umask(0o077)
    rows = resolve(args.prefix, index())
    row = rows["pdf"]
    if args.metadata:
        print(json.dumps(rows, indent=2))
    if args.table:
        t = list(jats(rows).iter("table-wrap"))[args.table - 1]
        print(text(t.find("label")), text(t.find("caption")))
        for mode in ["thead", "tbody", "tfoot"]:
            for i, tr in enumerate(t.xpath(".//" + mode + "/tr"), 1):
                print(mode, i, " | ".join(text(cell) for cell in tr))
        print(text(t.find("table-wrap-foot")))
    if args.search:
        for i, p in enumerate(read_pdf(row)["pages"], 1):
            page = " ".join(p.split())
            for m in re.finditer(args.search, page, re.I):
                print(i, page[max(0, m.start() - 100) : m.end() + 130])
    if args.page:
        if not args.render:
            print(read_pdf(row)["pages"][args.page - 1])
            return
        import pymupdf as fitz

        with fitz.open(file_for(row), filetype="pdf") as pdf:
            page = pdf[args.page - 1]
            rect = page.rect if not args.clip else fitz.Rect(args.clip) & page.rect
            if args.scale <= 0 or rect.is_empty or rect.get_area() * args.scale**2 > 30000000:
                raise ValueError("invalid crop or scale")
            pix = page.get_pixmap(matrix=fitz.Matrix(args.scale, args.scale), clip=rect, annots=False)
            dest = OUT / "exhibits"
            dest.mkdir(exist_ok=True)
            path = dest / f"{args.prefix}-p{args.page}.png"
            pix.save(str(path))
            print(path)


if __name__ == "__main__":
    main()
