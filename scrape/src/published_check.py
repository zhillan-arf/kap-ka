"""Independent spot check of the Dec 2026 report, outside the Indonesian frame."""

import hashlib
import itertools
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

URL = "https://static-content.springer.com/esm/art%3A10.1038%2Fs41586-020-03045-2/MediaObjects/41586_2020_3045_MOESM6_ESM.xlsx"
SHA = "e2075c0be2c054f04c072b6451bbf2b5c35b62b1689a12cfde1c824905efe324"


def compare(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA:
        raise ValueError("Review new source version before re-testing.")
    with ZipFile(path) as archive:
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    cols = defaultdict(dict)
    for cell in sheet.findall(".//{*}c"):
        col, row = re.fullmatch(r"([A-Z]+)(\d+)", cell.attrib["r"]).groups()
        value = cell.findtext("{*}v")
        if col != "A" and 3 <= int(row) <= 22 and value and cell.get("t", "n") == "n":
            cols[col][int(row)] = Decimal(value)
    if len(cols) != 39 or any(len(c) != 20 for c in cols.values()):
        raise ValueError("unexpected grid")
    pairs = list(itertools.combinations(cols, 2))
    hits = [p for p in pairs if cols[p[0]] == cols[p[1]]]
    print(len(pairs), "comparisons", len(hits), "matches", hits)
    shifted = sum(cols[a][r] == cols[b][r + 1] for a, b in pairs for r in range(3, 22))
    print(shifted, "individual equal cells after row shift across", len(pairs) * 19, "comparisons")
    print("unique traces", len({tuple(sorted(c.items())) for c in cols.values()}))


if __name__ == "__main__":
    compare(Path(sys.argv[1]))
