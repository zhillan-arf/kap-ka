import concurrent.futures as futures
import hashlib
import json
import os
import re
import urllib.parse

from acquire import Halt, Ledger, Skip, discover, now, xml


def pdf_ok(b):
    return b.startswith(b"%PDF-") and b"%%EOF" in b[-4096:]


def verified(meta, p, role, body):
    loc = urllib.parse.urlsplit(meta.get(role + "_url") or "")
    if loc.netloc != "pmc-oa-opendata" or loc.path != f"/{p}/{p}.{role}":
        raise Skip("url mismatch")
    sums = urllib.parse.parse_qs(loc.query)
    if sums.get("md5") != [hashlib.md5(body, usedforsecurity=False).hexdigest()]:
        raise Skip("source checksum")


def collect(db, ref):
    p = ref + ".1"
    base = f"https://pmc-oa-opendata.s3.amazonaws.com/{p}/{p}."

    def get(role, limit):
        return db.get(ref, role, base + role, limit)

    try:
        raw, mid = get("json", 150_000)
        meta = json.loads(raw)
        lic = meta.get("license_code")
        if not meta.get("is_pmc_openaccess") or lic not in ("CC BY", "CC0"):
            raise Skip("license")
        if meta.get("pmcid") != ref or meta.get("version") != 1:
            raise Skip("identity")
        if meta.get("is_retracted") or meta.get("is_manuscript"):
            raise Skip("status")
        if not meta.get("pdf_url"):
            raise Skip("no pdf")
        body, xid = get("xml", 4_000_000)
        verified(meta, p, "xml", body)
        doc = xml(body)
        if doc.tag != "article" or doc.get("article-type") != "research-article":
            raise Skip("type " + str(doc.get("article-type")))
        front = doc.find("./front/article-meta")
        if front is None or not any(
            re.search(r"\bIndonesia\b", " ".join(a.itertext()), re.I) for a in front.iter("aff")
        ):
            raise Skip("affiliation")
        if not any(
            (a.text or "").strip() in (ref, ref[3:])
            for a in front.findall("article-id")
            if a.get("pub-id-type") in ("pmc", "pmcid")
        ):
            raise Skip("pmcid")
        pdf, pid = get("pdf", 32_000_000)
        verified(meta, p, "pdf", pdf)
        if not pdf_ok(pdf):
            raise Skip("invalid PDF")
        for role, data, fid in [("json", raw, mid), ("xml", body, xid), ("pdf", pdf, pid)]:
            db.save(ref, role, data, fid, lic, meta.get("doi"))
        db.log(ref, "stored")
    except Skip as e:
        db.log(ref, str(e) if "HTTP" not in str(e) else "HTTP", e)
        if "429" in str(e) or "403" in str(e):
            raise Halt(str(e)) from e
    except Exception as e:
        if isinstance(e, Halt):
            raise
        db.log(ref, "error", repr(e))
        raise


def main():
    os.umask(0o077)
    db = Ledger("pmc")
    items = iter(p for p in discover(db) if not db.exists(p))
    print(now(), "start", db.left, flush=True)
    with futures.ThreadPoolExecutor(12) as pool:
        pending = set()
        while True:
            slots = min(12, db.left // 37_000_000)
            while len(pending) < slots:
                ref = next(items, None)
                if ref is None:
                    break
                pending.add(pool.submit(collect, db, ref))
            if not pending:
                break
            done, pending = futures.wait(pending, return_when=futures.FIRST_COMPLETED)
            for job in done:
                job.result()
            if db.count >= 20 and db.count < 32 and not db.db.execute("select 1 from blobs").fetchone():
                raise Halt("check validation")
    print(now(), "finish", db.left)


if __name__ == "__main__":
    main()
