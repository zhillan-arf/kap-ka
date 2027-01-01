"""Small separate reference check of archived correction and concern links."""

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import time
from collections import Counter

import requests
from lxml import etree as ET

from corpus import OUT, index, jats, lines, text

XLINK = "{http://www.w3.org/1999/xlink}href"
REL = {"expression-of-concern", "correction-forward"}
BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com/"
ROOT = OUT / "status"
META_LIMIT = 150_000
XML_LIMIT = 300_000


def targets():
    known = {d["id"] for d in lines(OUT / "rights.jsonl") if REL.intersection(d.get("related", []))}
    for ref, rows in index().items():
        if rows["pdf"]["sha"][:14] not in known:
            continue
        for rel in jats(rows).findall("./front/article-meta//related-article"):
            if rel.get("related-article-type") in REL:
                key = rel.get(XLINK)
                if not re.fullmatch("PMC[0-9]+", key or ""):
                    raise ValueError("unsupported notice ID")
                yield {"ref": ref, "notice": key, "kind": rel.get("related-article-type")}


def get(session, notice, ext, cap, receipts):
    key = notice + ".1"
    url = BUCKET + key + "/" + key + "." + ext
    receipt = {"url": url, "utc": dt.datetime.now(dt.UTC).isoformat(), "reserved": cap}
    time.sleep(0.4)
    with session.get(url, timeout=(10, 22), stream=True, allow_redirects=False) as r:
        receipt["status"] = r.status_code
        receipts.append(receipt)
        if r.status_code in (401, 403, 429) or r.status_code >= 500:
            raise RuntimeError("access or server failure")
        if r.status_code != 200 or not 0 < int(r.headers.get("Content-Length", "-1")) < cap:
            return None
        raw = r.raw.read(cap)
        if len(raw) != int(r.headers["Content-Length"]) or len(raw) >= cap:
            raise ValueError("length mismatch")
        receipt.update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
        return raw


def download(links):
    # One-shot independent budget including all attempted responses. Only metadata and notices.
    if not 0 < len(links) <= 80 or len(links) != len({r["notice"] for r in links}):
        raise ValueError("review scope and duplicates before access")
    ROOT.mkdir(mode=0o700)
    with requests.Session() as s, (ROOT / "receipts.jsonl").open("x") as out:
        s.trust_env = False
        s.headers.update(
            {"Accept-Encoding": "identity", "User-Agent": "KapKa/0.1 (publication status check)"}
        )
        for i, record in enumerate(links, 1):
            notice = record["notice"]
            receipt = dict(**record, requests=[], state="unavailable")
            try:
                meta = get(s, notice, "json", META_LIMIT, receipt["requests"])
                if not meta:
                    continue
                obj = json.loads(meta)
                if obj["pmcid"] != notice or obj["version"] != 1:
                    raise ValueError("source ID mismatch")
                receipt.update(license=obj.get("license_code"), doi=obj.get("doi"))
                if obj.get("license_code") not in {"CC BY", "CC0"} or not obj.get("is_pmc_openaccess"):
                    receipt["state"] = "rights review"
                    continue
                body = get(s, notice, "xml", XML_LIMIT, receipt["requests"])
                if not body:
                    continue
                from pmc import verified

                verified(obj, notice + ".1", "xml", body)
                xml = ET.fromstring(
                    body, parser=ET.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
                )
                kind = xml.get("article-type")
                receipt.update(article_type=kind)
                if kind not in {
                    "correction",
                    "expression-of-concern",
                    "retraction",
                    "partial-retraction",
                }:
                    receipt["state"] = "check article type"
                    continue
                (ROOT / (notice + ".xml")).write_bytes(body)
                (ROOT / (notice + ".json")).write_bytes(meta)
                receipt["state"] = "saved"
            finally:
                print(json.dumps(receipt), file=out, flush=True)
                if i % 10 == 0:
                    print(i, receipt["state"], flush=True)


def inspect():
    docs = index()
    states = Counter()
    nbytes = reserved = 0
    with (ROOT / "contexts.jsonl").open("w") as out:
        for r in lines(ROOT / "receipts.jsonl"):
            states[r["state"]] += 1
            nbytes += sum(req.get("bytes", 0) for req in r["requests"])
            reserved += sum(req["reserved"] for req in r["requests"])
            if r["state"] != "saved":
                continue
            notice = r["notice"]
            meta = (ROOT / (notice + ".json")).read_bytes()
            xml = (ROOT / (notice + ".xml")).read_bytes()
            for body, rec in zip((meta, xml), r["requests"], strict=True):
                if hashlib.sha256(body).hexdigest() != rec["sha256"]:
                    raise ValueError("changed notice")
            root = ET.fromstring(
                xml, parser=ET.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
            )
            links = [el.get(XLINK, "") for el in root.iter("related-article")]
            doi = docs[r["ref"]]["pdf"]["doi"]
            back = any(s and s.lower() in (r["ref"].lower(), (doi or "").lower()) for s in links)
            body = root.find("body")
            content = " ".join(text(e) for e in body) if body is not None else ""
            print(
                json.dumps(
                    dict(notice=notice, ref=r["ref"], back=back, links=links, text=content),
                    ensure_ascii=False,
                ),
                file=out,
            )
    print("states", states, "body bytes", nbytes, "reserved", reserved)
    print("matching reverse link", Counter(r["back"] for r in lines(ROOT / "contexts.jsonl")))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch-once", action="store_true")
    opts = parser.parse_args()
    if opts.fetch_once:
        download(list(targets()))
    inspect()
