"""Read Crossref status metadata for selected public DOIs. Never send case details."""

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import time
from urllib.parse import quote

import requests

from corpus import OUT, index
from evidence import resolve


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("prefix", nargs="+")
    args = parser.parse_args()
    data = index()
    os.umask(0o077)
    path = OUT / "notices"
    path.mkdir(exist_ok=True)
    total = 0
    if len(args.prefix) > 12:
        raise ValueError("limited spot check")
    session = requests.Session()
    session.trust_env = False
    for prefix in args.prefix:
        doi = resolve(prefix, data)["pdf"]["doi"]
        if not doi or not re.fullmatch(r"10\.\d{4,9}/[\w.()/-]+", doi):
            print(prefix, "missing or nonstandard DOI")
            continue
        url = "https://api.crossref.org/works/" + quote(doi, safe="/")
        out = path / (prefix + ".json")
        if not out.exists():
            time.sleep(2)
            stamp = dt.datetime.now(dt.UTC).isoformat()
            with session.get(
                url,
                timeout=(10, 25),
                allow_redirects=False,
                stream=True,
                headers={
                    "User-Agent": "KapKa/0.1 (open bibliography checks)",
                    "Accept-Encoding": "identity",
                },
            ) as r:
                if r.status_code != 200:
                    print(prefix, r.status_code)
                    if r.status_code in [401, 403, 429] or r.status_code >= 500:
                        break
                    continue
                body = r.raw.read(1_000_000)
                total += len(body)
                if len(body) >= 1_000_000:
                    print(prefix, "oversize")
                    continue
                msg = json.loads(body)["message"]
                if msg["DOI"].lower() != doi.lower():
                    raise ValueError("identity mismatch")
                record = {
                    k: msg.get(k)
                    for k in [
                        "DOI",
                        "title",
                        "updated-by",
                        "update-to",
                        "relation",
                        "is-referenced-by-count",
                        "indexed",
                        "published",
                        "subtype",
                    ]
                }
                record.update(
                    url=url,
                    stamp=stamp,
                    response_sha256=hashlib.sha256(body).hexdigest(),
                    received=len(body),
                )
                out.write_text(json.dumps(record, ensure_ascii=False, indent=2))
        record = json.loads(out.read_text())
        print(
            prefix,
            record["stamp"],
            record["is-referenced-by-count"],
            record["updated-by"],
            record["update-to"],
            str(record["relation"])[:350],
        )
    print("metadata bytes this run", total)


if __name__ == "__main__":
    main()
