"""Offline, manifest-bound checks of selected observations. The review spec stays private."""

import hashlib
import itertools
import json
import math
import os
import re
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pymupdf as fitz
import pypdfium2 as pdfium
from PIL import Image
from scipy.special import fdtrc

from corpus import OUT, file_for, index, jats, lines, text
from evidence import resolve


def require(check, label):
    if not check:
        raise ValueError(label)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sha_file(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def f2_tail(x, df):
    """Closed form, independent of the SciPy function used by the initial screen."""
    require(df > 0 and x >= 0, "invalid df or F")
    return math.exp(-df / 2 * math.log1p(2 * x / df))


def interaction_floor(n, means, sd, half=0.005):
    """Conservative lower bound for the ordinary complete-case group x time F.

    The subject-by-time residual SS cannot exceed the sum of within-cell SS.
    For two groups the interaction SS is n1*n2/N times the squared norm of
    the centred difference of the group mean profiles. Re-express that norm
    using pairwise differences, then shrink each difference by four half units.
    """
    k = len(means[0])
    require(len(n) == len(means) == len(sd) == 2 and k >= 2, "two groups, >=2 time points")
    require(all(len(row) == k for row in [*means, *sd]), "incomplete group")
    require(min(n) > 1 and half >= 0 and min(map(min, sd)) >= 0, "invalid sizes")
    d = [a - b for a, b in zip(*means, strict=True)]
    ss_min = (
        math.prod(n)
        / sum(n)
        / k
        * sum(max(abs(x - y) - 4 * half, 0) ** 2 for x, y in itertools.combinations(d, 2))
    )
    cap = sum((size - 1) * sum((s + half) ** 2 for s in arr) for size, arr in zip(n, sd, strict=True))
    require(cap > 0, "constant data")
    return {"ss_min": ss_min, "sse_max": cap, "f_min": ss_min * (sum(n) - 2) / cap}


def mixed_test(a):
    x, df, p, precision = a["x"], a["df2"], a["p"], a["digits"]
    require(a["df1"] == 2 and 0 < p < 1, "requires F(2, df) and an interior p")
    half = 0.5 * 10 ** (-precision)
    lo, hi = f2_tail(x + half, df), f2_tail(max(0, x - half), df)
    require(math.isclose(f2_tail(x, df), fdtrc(2, df, x), abs_tol=1e-11), "engine discrepancy")
    bounds = interaction_floor(a["n"], a["means"], a["sd"], a["cell_half"])
    require(df == (sum(a["n"]) - 2) * (len(a["means"][0]) - 1), "df mismatch")
    return {
        "upper_tail": f2_tail(x, df),
        "p_from_printed_f": [lo, hi],
        "p_printed": [p - half, p + half],
        "intervals_disjoint": lo > p + half or hi < p - half,
        "different_sides_05": (lo > 0.05 > p + half) or (hi < 0.05 < p - half),
        "hypothetical_f": [[v, f2_tail(v, df)] for v in a["alternatives"]],
        "conditional_bound": bounds,
    }


def binary_table(b):
    """One denominator and mutually exclusive binary outcomes, simple raw counts."""
    (a, c), (d, e) = b["cells"]
    n, conclusion = b["n"], b["conclusion"]
    require(min(a, c, d, e) > 0 and a + c + d + e == n and 0 <= conclusion <= n, "bad margins")
    return {
        "column_totals": [a + d, c + e],
        "table_percent": 100 * (a + d) / n,
        "conclusion_percent": 100 * conclusion / n,
        "difference": conclusion - (a + d),
        "crude_or_first_vs_second": (a * e) / (c * d),
    }


def compact(s):
    return "".join(s.casefold().split())


def verify_tokens(s, expected, where):
    for phrase in expected:
        require(compact(phrase) in compact(s), f"{where} missing anchor {phrase!r}")


def embedded(doc, page, bbox):
    """Resolve the actual PDF placement, then SHA-256 the decoded native samples."""
    candidates = [
        im
        for im in doc[page - 1].get_image_info(hashes=True, xrefs=True)
        if all(abs(x - y) < 0.02 for x, y in zip(im["bbox"], bbox, strict=True))
    ]
    require(len(candidates) == 1 and candidates[0]["xref"] > 0, "ambiguous panel")
    v = candidates[0]
    require(0 < v["width"] * v["height"] <= 12_000_000, "large panel")
    pix = fitz.Pixmap(doc, v["xref"])
    return dict(
        page=page,
        box=bbox,
        xref=v["xref"],
        size=[pix.width, pix.height],
        channels=pix.n,
        alpha=pix.alpha,
        mask=doc.xref_get_key(v["xref"], "SMask")[0],
        sha256=sha(pix.samples),
    )


def frame(im):
    """Align boxed plots by the outer axis rules, without using plotted values."""
    dark = np.asarray(im.convert("L")) < 150
    x, y = [np.where(dark.mean(axis=i) > 0.45)[0] for i in (0, 1)]
    require(len(x) >= 2 and len(y) >= 2, "missing axes")
    box = [int(x[0]), int(y[0]), int(x[-1]) + 1, int(y[-1]) + 1]
    require(box[2] - box[0] > im.width / 2 and box[3] - box[1] > im.height / 2, "small axes")
    return box


def correlation(image1, image2, band="L"):
    """Fixed preselected regions, no alignment search or optimization."""

    def centre(im):
        pic = im.convert("L") if band == "L" else im.convert("RGB").getchannel(band)
        a = np.array(pic.resize((160, 160), Image.Resampling.LANCZOS), dtype=float)[8:-8, 8:-8]
        return a.flatten()

    a, b = centre(image1), centre(image2)
    if min(a.std(), b.std()) < 1:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def checked_jpeg(info, role, source, meta, xml):
    path = OUT / "checks" / info["file"]
    require(
        re.fullmatch(r"PMC\d+-\d+\.jpg", path.name) and path.parent == OUT / "checks", "bad filename"
    )
    raw = path.read_bytes()
    require(
        sha(raw) == info["sha256"] == source["sha256"] and len(raw) == source["bytes"], "media changed"
    )
    url = urlsplit(source["url"])
    match = [urlsplit(uri) for uri in meta["media_urls"] if urlsplit(uri).path == url.path]
    require(len(match) == 1 and url.path.startswith("/" + role["ref"] + "."), "wrong media object")
    md5 = hashlib.md5(raw, usedforsecurity=False).hexdigest()
    require(parse_qs(match[0].query)["md5"] == [md5], "source checksum mismatch")
    el = list(xml.iter("fig"))[info["ordinal"] - 1].find(".//graphic")
    require(el.get("{http://www.w3.org/1999/xlink}href") == url.path.split("/")[-1], "wrong JATS link")
    with Image.open(path) as im:
        require(im.size == tuple(info["size"]), "unexpected dimensions")
        return im.convert("RGB")


def replay(item, docs, sources):
    rows = resolve(item["pdf_sha256"], docs)
    for name, role in rows.items():
        require(sha_file(file_for(role)) == role["sha"] == item["parents"][name], "changed parent")
    path = file_for(rows["pdf"])
    report = {"ticket": item["ticket"], "parents": item["parents"]}
    xml = jats(rows) if "xml" in rows else None
    if "jats" in item:
        verify_tokens(text(xml), item["jats"], "XML")
    planes = {}
    with pdfium.PdfDocument(path) as doc:
        for num, anchors in item["pages"].items():
            page = doc[int(num) - 1]
            verify_tokens(page.get_textpage().get_text_bounded(), anchors, "PDF p" + num)
        report["checked_pages"] = list(item["pages"])
        if "placements" in item:
            panels = []
            with fitz.open(path, filetype="pdf") as doc2:
                for name, n, box in item["placements"]:
                    panel = embedded(doc2, n, box)
                    panels.append(panel)
                    page = doc[n - 1]
                    scale = 1.75
                    require(page.get_width() * page.get_height() * scale**2 < 12_000_000, "large render")
                    im = page.render(scale=scale, draw_annots=False).to_pil().convert("RGB")
                    planes[name] = im.crop(tuple(round(v * scale) for v in box))
            require(len(panels) == 2, "need two placements")
            require(panels[0]["sha256"] == panels[1]["sha256"], "different decoded panels")
            report["panels"] = panels
    if "media" in item:
        meta = json.loads(file_for(rows["json"]).read_bytes())
        for spec in item["media"]:
            im = checked_jpeg(spec, rows["pdf"], sources[spec["file"]], meta, xml)
            for name, box in spec["regions"].items():
                require(
                    0 <= box[0] < box[2] <= im.width and 0 <= box[1] < box[3] <= im.height, "bad crop"
                )
                require(name not in planes, "duplicate region")
                planes[name] = im.crop(tuple(box))
        if item.get("align_axes"):
            boxes = {key: frame(im) for key, im in planes.items()}
            report["axis_frames"] = boxes
            for key, box in boxes.items():
                planes[key + "_axes"] = planes[key].crop(box)
        report["correlations"] = [
            [a, b, band, correlation(planes[a], planes[b], band)] for a, b, band in item["pairs"]
        ]
    if "mixed" in item:
        report["F"] = mixed_test(item["mixed"])
    if "binary" in item:
        report["counts"] = binary_table(item["binary"])
    return report


def main():
    os.umask(0o077)
    docs = index()
    spec = json.loads((OUT / "desk.json").read_bytes())
    require(len({x["ticket"] for x in spec}) == len(spec), "duplicate ticket")
    sources = {x["file"]: x for x in lines(OUT / "checks" / "sources.jsonl")}
    reports = [replay(item, docs, sources) for item in spec]
    with (OUT / "replay.json").open("w") as f:
        json.dump(reports, f, indent=2, allow_nan=False)
    for result in reports:
        print(result["ticket"], result.get("F", result.get("counts", result.get("correlations"))))
        for panel in result.get("panels", []):
            print(panel["xref"], panel["mask"], panel["size"], panel["sha256"])


if __name__ == "__main__":
    main()
