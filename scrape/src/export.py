"""Restore S3 to portable files. Seal after both collectors have exited."""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from acquire import LIMITS, now, sha
from store import BUCKET, RUN, client, key

STAGE = RUN / "stage"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_lines(path, rows):
    with path.open("w") as f:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False, sort_keys=True), file=f)


def records(lane, final):
    with sqlite3.connect(f"file:{RUN}/{lane}.db?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        if final:
            if db.execute("pragma integrity_check").fetchone()[0] != "ok":
                raise ValueError("damaged ledger")
            for table in ["fetch", "result"]:
                write_lines(
                    STAGE / f"{lane}-{table}.jsonl",
                    (dict(row) for row in db.execute("select * from " + table + " order by rowid")),
                )
            if db.execute("select sum(charged) from fetch").fetchone()[0] > LIMITS[lane]:
                raise ValueError("budget exceeded")
            if db.execute("select count(*) from fetch where status is null").fetchone()[0]:
                raise ValueError("open reservation")
            if db.execute("""select b.ref from blobs b left join result r using(ref)
                where coalesce(r.state,'')!='stored'""").fetchone():
                raise ValueError("uncommitted objects")
            if db.execute(
                """select ref from result left join blobs using(ref) where state='stored'
                    group by ref having count(role)!=?""",
                (3 if lane == "pmc" else 2,),
            ).fetchone():
                raise ValueError("incomplete article")
        return [
            dict(row, lane=lane, key=key(row["sha"]))
            for row in db.execute("""
             select b.*,f.url,f.stamp,f.etag,f.modified,r.stamp as committed
             from blobs b join fetch f on b.fetch_id=f.id join result r on r.ref=b.ref
             where r.state='stored' order by b.ref,b.role""")
        ]


def stage(final):
    t = time.monotonic()
    STAGE.mkdir(mode=0o700, exist_ok=True)
    locks = []
    if final:
        for lane in LIMITS:
            handle = (RUN / f"{lane}.lock").open("a")
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locks.append(handle)
    rows = [row for lane in LIMITS for row in records(lane, final)]
    expected = {r["key"]: r["size"] for r in rows}
    print(now(), len(rows), len(expected), sum(expected.values()), flush=True)
    s3 = client()
    if final:
        pages = s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET)
        inventory = {o["Key"]: o["Size"] for page in pages for o in page.get("Contents", [])}
        if inventory != expected:
            raise ValueError(("LIST mismatch", list(inventory.items() ^ expected.items())[:5]))

    def restore(k):
        path = STAGE / k
        if not final and path.exists() and digest(path) == path.name:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        obj = s3.get_object(Bucket=BUCKET, Key=k)
        payload = obj["Body"].read()
        if len(payload) != expected[k] or sha(payload) != path.name:
            raise ValueError(k)
        temp = path.with_suffix(".part")
        temp.write_bytes(payload)
        temp.chmod(0o400)
        temp.replace(path)
        return True

    with ThreadPoolExecutor(8) as pool:
        restored = sum(pool.map(restore, expected))
    write_lines(STAGE / "objects.jsonl", rows)
    if final:
        meta = STAGE / "discovery"
        meta.mkdir(exist_ok=True)
        for glob in ("epmc-*.json", "*.robots", "*.html", "*.log"):
            for path in RUN.glob(glob):
                shutil.copyfile(path, meta / path.name)
    print(now(), "restored", restored, round(time.monotonic() - t, 2), flush=True)


def seal():
    objects = {
        r["key"]: r["sha"] for r in map(json.loads, (STAGE / "objects.jsonl").read_text().splitlines())
    }
    paths = sorted(p for p in STAGE.rglob("*") if p.is_file() and p != STAGE / "SHA256SUMS")
    hashes = {str(p.relative_to(STAGE)): digest(p) for p in paths}
    if {k: v for k, v in hashes.items() if k.startswith("raw/")} != objects:
        raise ValueError("raw inventory differs")
    with (STAGE / "SHA256SUMS").open("w") as f:
        for k, v in hashes.items():
            print(v + "  " + k, file=f)
    print("seal", len(paths), digest(STAGE / "SHA256SUMS"))


def verify(base, root):
    if base.is_symlink() or (base / "SHA256SUMS").is_symlink():
        raise ValueError("symlinked archive root or manifest")
    contents = (base / "SHA256SUMS").read_bytes()
    if sha(contents) != root:
        raise ValueError("wrong manifest")
    rows = [line.split("  ", 1) for line in contents.decode().splitlines()]
    keys = {k for h, k in rows}
    if not keys or len(keys) != len(rows) or "SHA256SUMS" in keys:
        raise ValueError("invalid manifest inventory")
    observed = set()
    for path in base.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError("unexpected entry " + str(path.relative_to(base)))
        if path.is_file():
            observed.add(str(path.relative_to(base)))
    if observed != keys | {"SHA256SUMS"}:
        raise ValueError("archive inventory differs")

    def check(row):
        h, k = row
        path = base / k
        if not path.resolve().is_relative_to(base.resolve()) or path.is_symlink() or digest(path) != h:
            raise ValueError(k)
        return path.stat().st_size

    with ThreadPoolExecutor(8) as pool:
        print(now(), "verified", len(rows), sum(pool.map(check, rows)), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["stage", "final", "verify"])
    parser.add_argument("path", type=Path, nargs="?")
    parser.add_argument("root", nargs="?")
    args = parser.parse_args()
    if args.mode == "verify":
        verify(args.path, args.root)
    else:
        stage(args.mode == "final")
        if args.mode == "final":
            seal()
