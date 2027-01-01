"""Trial collector. Every body has a durable reservation before the GET."""

import datetime as dt
import fcntl
import hashlib
import json
import os
import random
import re
import sqlite3
import threading
import time
import urllib.parse as url

import requests
from lxml import etree as ET

from store import BUCKET, RUN, client, key

LIMITS = {"pmc": 13_600_000_000, "ojs": 950_000_000}
QUERY = 'AFF:Indonesia AND OPEN_ACCESS:y AND IN_PMC:y AND HAS_PDF:y AND (LICENSE:"cc by" OR LICENSE:"cc0") AND FIRST_PDATE:[2017-01-01 TO 2026-12-31]'
UA = "KapKa/0.1 (academic integrity pilot; open access)"
LOCAL = threading.local()


def now():
    return dt.datetime.now(dt.UTC).isoformat(timespec="milliseconds")


class Skip(Exception):
    pass


class Redirect(Skip):
    pass


class Halt(Exception):
    pass


def xml(data):
    return ET.fromstring(
        data, parser=ET.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
    )


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Ledger:
    def __init__(self, lane):
        self.lane = lane
        self.guard = open(RUN / f"{lane}.lock", "a")
        fcntl.flock(self.guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.db = sqlite3.connect(RUN / f"{lane}.db", check_same_thread=False, isolation_level=None)
        self.lock = threading.RLock()
        self.db.executescript("""
        pragma journal_mode=WAL;
        pragma synchronous=FULL;
        create table if not exists fetch(id integer primary key, stamp, ref, url, role, status, charged, seconds, note, etag, modified);
        create table if not exists blobs(ref,role,sha,size,fetch_id,license,doi,primary key(ref,role));
        create table if not exists result(ref primary key,stamp,state,detail);
        """)
        self.left = (
            LIMITS[lane] - self.db.execute("select coalesce(sum(charged),0) from fetch").fetchone()[0]
        )
        self.s3 = client()
        self.s3.head_bucket(Bucket=BUCKET)
        self.next_at = {}
        self.count = 0

    def log(self, ref, state, detail=""):
        with self.lock:
            self.db.execute(
                "insert or replace into result values(?,?,?,?)", (ref, now(), state, str(detail)[:500])
            )
            self.count += 1
            if self.count % 100 == 0 or self.count in (1, 10):
                print(
                    now(),
                    self.count,
                    self.left,
                    self.db.execute("select state,count(*) from result group by state").fetchall(),
                    flush=True,
                )

    def exists(self, ref):
        with self.lock:
            return self.db.execute("select 1 from result where ref=?", (ref,)).fetchone()

    def save(self, ref, role, data, fid, lic, doi):
        digest = sha(data)
        with self.lock:
            prior = self.db.execute(
                "select sha from blobs where ref=? and role=?", (ref, role)
            ).fetchone()
            if prior:
                if prior[0] != digest:
                    raise Skip("version changed")
                return
        self.s3.put_object(
            Bucket=BUCKET,
            Key=key(digest),
            Body=data,
            Metadata={"sha256": digest},
            ContentType={
                "xml": "application/xml",
                "pdf": "application/pdf",
                "json": "application/json",
                "landing": "text/html",
            }.get(role, "application/octet-stream"),
        )
        with self.lock:
            self.db.execute(
                "insert into blobs values(?,?,?,?,?,?,?)", (ref, role, digest, len(data), fid, lic, doi)
            )

    def get(self, ref, role, uri, cap, delay=0.08, tries=2):
        host = url.urlsplit(uri).hostname
        if not hasattr(LOCAL, "session"):
            LOCAL.session = requests.Session()
            LOCAL.session.trust_env = False
            LOCAL.session.headers.update({"User-Agent": UA, "Accept-Encoding": "identity"})
        for attempt in range(tries):
            with self.lock:
                if self.left < cap:
                    raise Halt("byte limit")
                wait = max(0, self.next_at.get(host, 0) - time.monotonic())
                self.next_at[host] = time.monotonic() + wait + delay
                fid = self.db.execute(
                    "insert into fetch(stamp,ref,url,role,charged) values(?,?,?,?,?)",
                    (now(), ref, uri, role, cap),
                ).lastrowid
                self.left -= cap
            time.sleep(wait)
            t = time.monotonic()
            status = 0
            note = ""
            size = cap
            h = {}
            try:
                with LOCAL.session.get(uri, timeout=(8, 45), allow_redirects=False, stream=True) as r:
                    status = r.status_code
                    h = r.headers
                    length = int(h.get("Content-Length", -1))
                    if status != 200:
                        size = min(length, cap) if length >= 0 else min(65536, cap)
                        if status in (301, 302, 303, 307, 308):
                            raise Redirect(h.get("Location", ""))
                        raise Skip(f"HTTP {status}")
                    if length > cap:
                        size = min(65536, cap)
                        raise Skip("oversize")
                    if h.get("Content-Encoding", "identity") != "identity":
                        raise Skip("encoding")
                    data = r.raw.read(cap)
                    if length < 0 and len(data) == cap:
                        raise Skip("oversize")
                    if length >= 0 and len(data) != length:
                        raise Skip("short body")
                    size = len(data)
                    return data, fid
            except Exception as e:
                note = type(e).__name__ + " " + str(e)[:140]
                if isinstance(e, Redirect):
                    raise
                if attempt + 1 == tries or status not in (0, 500, 502, 503, 504) or "Retry-After" in h:
                    raise Skip(note) from e
            finally:
                with self.lock:
                    self.db.execute(
                        "update fetch set status=?,charged=?,seconds=?,note=?,etag=?,modified=? where id=?",
                        (
                            status,
                            size,
                            round(time.monotonic() - t, 4),
                            note,
                            h.get("ETag"),
                            h.get("Last-Modified"),
                            fid,
                        ),
                    )
                    self.left += cap - size
            time.sleep(3 + random.random())


def discover(db):
    cursor = "*"
    found = {}
    for page in range(60):
        path = RUN / f"epmc-{page:02}.json"
        if not path.exists():
            uri = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + url.urlencode(
                dict(query=QUERY, format="json", cursorMark=cursor, pageSize=1000)
            )
            data, fid = db.get("frame", "search", uri, 5_000_000, delay=1.1, tries=3)
            json.loads(data)
            path.with_suffix(".tmp").write_bytes(data)
            path.with_suffix(".tmp").replace(path)
        doc = json.loads(path.read_bytes())
        assert doc["request"]["queryString"] == QUERY and doc["request"]["cursorMark"] == cursor
        for row in doc["resultList"]["result"]:
            if re.fullmatch(r"PMC[0-9]+", row.get("pmcid", "")):
                found[row["pmcid"]] = row
        print(page, doc["hitCount"], len(found), flush=True)
        if not doc.get("nextCursorMark") or doc["nextCursorMark"] == cursor:
            break
        cursor = doc["nextCursorMark"]
    return sorted(
        (p for p, v in found.items() if "abstract" not in v.get("pubType", "").lower()),
        key=lambda p: sha(("kapka1:" + p).encode()),
    )


if __name__ == "__main__":
    os.umask(0o077)
    db = Ledger("pmc")
    print(len(discover(db)))
