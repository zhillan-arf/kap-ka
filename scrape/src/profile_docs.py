"""Extract native page text and placement fingerprints without OCR or model inference."""

import gzip
import json
import os
import re
import resource
import signal
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import pymupdf as fitz
from lxml import html

from corpus import OUT, derived, file_for, index, jats, read_pdf, text


def timeout(*args):
    raise TimeoutError("per-file timeout")


def setup():
    signal.signal(signal.SIGALRM, timeout)
    resource.setrlimit(resource.RLIMIT_AS, (3_000_000_000, 3_000_000_000))
    fitz.TOOLS.mupdf_display_errors(False)
    fitz.TOOLS.mupdf_display_warnings(False)


def extract(row):
    path = derived(row)
    if path.is_file():
        return read_pdf(row)
    t = time.process_time()
    record = {"pages": [], "images": [], "skips": 0, "error": ""}
    try:
        with fitz.open(file_for(row), filetype="pdf") as doc:
            record.update(page_count=len(doc), repaired=doc.is_repaired, encrypted=doc.needs_pass)
            if doc.needs_pass or len(doc) > 300:
                raise ValueError("encrypted or too long")
            for page in doc:
                record["pages"].append(page.get_text("text", sort=False)[:120_000])
                info = page.get_image_info()
                if not info:
                    continue
                if sum(i["width"] * i["height"] for i in info) > 55_000_000:
                    record["skips"] += 1
                    continue
                for i in page.get_image_info(hashes=True):
                    w, h = i["width"], i["height"]
                    if min(w, h) >= 100 and w * h >= 80_000:
                        record["images"].append(
                            [page.number + 1, w, h, i["digest"].hex(), [round(v, 2) for v in i["bbox"]]]
                        )
    except Exception as e:
        record["error"] = repr(e)[:150]
    record["cpu"] = round(time.process_time() - t, 4)
    with gzip.open(path.with_suffix(".tmp"), "wt", compresslevel=3) as f:
        json.dump(record, f, ensure_ascii=False)
    path.with_suffix(".tmp").replace(path)
    return record


def work(pair):
    ref, rows = pair
    signal.alarm(70)
    try:
        row = rows["pdf"]
        pdf = extract(row)
        d = {k: row[k] for k in ["lane", "doi", "license", "size", "sha", "ref"]}
        d.update(
            {k: pdf.get(k) for k in ["error", "repaired", "cpu", "skips", "page_count", "encrypted"]}
        )
        pages = pdf["pages"]
        d.update(
            chars=sum(map(len, pages)),
            sparse=sum(len(p.strip()) < 100 for p in pages),
            placements=len(pdf["images"]),
            bytes_total=sum(r["size"] for r in rows.values()),
            doi_visible=bool(
                d["doi"] and d["doi"].lower() in re.sub(r"\s+", "", "".join(pages)).lower()
            ),
        )
        if "xml" in rows:
            doc = jats(rows)
            meta = doc.find("./front/article-meta")
            journal = doc.find("./front/journal-meta")
            body = doc.find("body")
            d.update(
                lang=doc.get("{http://www.w3.org/XML/1998/namespace}lang"),
                title=text(meta.find("title-group/article-title")),
                journal=text(journal.find(".//journal-title")),
                issn=[text(i) for i in journal.findall("issn")],
                tables=len(doc.findall(".//table-wrap")),
                structured=len(doc.findall(".//table-wrap//table")),
                figures=len(doc.findall(".//fig")),
                supp=len(doc.findall(".//supplementary-material")),
                xml_bytes=rows["xml"]["size"],
                body_chars=len(text(body)),
                references=len(doc.findall("./back/ref-list/ref")),
                related=[r.get("related-article-type") for r in meta.iter("related-article")],
                license_links=[
                    a.get("{http://www.w3.org/1999/xlink}href") for a in meta.iter("license")
                ],
                doi_xml=text(meta.find('article-id[@pub-id-type="doi"]')),
            )
        else:
            doc = html.fromstring(file_for(rows["landing"]).read_bytes())

            def get(name):
                return next(iter(doc.xpath("//meta[@name=$name]/@content", name="citation_" + name)), "")

            d.update(
                lang=get("language"),
                title=get("title"),
                journal=get("journal_title"),
                issn=[get("issn")],
                date=get("publication_date"),
            )
        return d
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    os.umask(0o077)
    (OUT / "pages").mkdir(exist_ok=True)
    t = time.monotonic()
    pairs = list(index().items())
    if len(sys.argv) > 1:
        pairs = pairs[: int(sys.argv[1])]
    with (
        ProcessPoolExecutor(6, initializer=setup, max_tasks_per_child=180) as pool,
        (OUT / "profile.tmp").open("w") as f,
    ):
        for i, d in enumerate(pool.map(work, pairs, chunksize=10)):
            print(json.dumps(d, ensure_ascii=False), file=f)
            if i % 200 == 0:
                print(i, round(time.monotonic() - t, 2), d["error"])
    (OUT / "profile.tmp").replace(OUT / "profile.jsonl")
    print("done", len(pairs), round(time.monotonic() - t, 2))
