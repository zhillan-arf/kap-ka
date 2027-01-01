"""Read-only benchmark in the evaluation image. No queue, session, network, OCR or agent."""

import hashlib
import json
import os
import resource
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import paper_eval
from paper_eval.checks import deterministic
from paper_eval.config import Settings
from paper_eval.extraction import ExtractionFailed, run_child

DATA = Path("/data")
OUT = Path("/out")


def read_one(row):
    start = time.monotonic()
    digest = row["sha"]
    if row["key"] != f"raw/sha256/{digest[:2]}/{digest}":
        raise ValueError("noncanonical object")
    body = (DATA / row["key"]).read_bytes()
    if hashlib.sha256(body).hexdigest() != digest:
        raise ValueError("input changed")
    result = {"sha": digest}
    try:
        settings = Settings(ocr_pages=0)
        extraction = run_child(body, settings)
        checks, findings, prints = deterministic(extraction)
        result.update(
            status="complete",
            pages=len(extraction.pages),
            extractor=extraction.extractor,
            warnings=extraction.warnings,
            checks=[c.model_dump(exclude={"procedure", "note"}) for c in checks],
            findings=[f.model_dump(exclude={"alternative", "next_step"}) for f in findings],
            fingerprints=dict(Counter(p.kind for p in prints)),
        )
    except ExtractionFailed as exc:
        result["status"] = exc.code
    except Exception as exc:
        result["status"] = "unhandled_" + type(exc).__name__
    result["seconds"] = round(time.monotonic() - start, 4)
    return result


def main():
    os.umask(0o077)
    here = Path(paper_eval.__file__).parent
    versions = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(here.glob("*.py"))}
    (OUT / "modules.json").write_text(json.dumps(versions, indent=2) + "\n")
    rows = [
        r
        for line in (DATA / "objects.jsonl").read_text().splitlines()
        if (r := json.loads(line))["role"] == "pdf"
    ]
    if Path("/desk.json").is_file():
        first = {v["pdf_sha256"] for v in json.loads(Path("/desk.json").read_bytes())}
        rows.sort(key=lambda r: r["sha"] not in first)
    if len(sys.argv) > 1:
        rows = rows[: int(sys.argv[1])]
    t = time.monotonic()
    counts = Counter()
    with (OUT / "checks.jsonl").open("x") as f, ThreadPoolExecutor(8) as pool:
        for i, result in enumerate(pool.map(read_one, rows), 1):
            counts[result["status"]] += 1
            print(json.dumps(result, ensure_ascii=False), file=f)
            if i in (5, 20, 50) or i % 250 == 0 or i == len(rows):
                f.flush()
                print("assessed", i, counts, round(time.monotonic() - t, 2), "s", flush=True)
    for role, kind in (("child", resource.RUSAGE_CHILDREN), ("parent", resource.RUSAGE_SELF)):
        stats = resource.getrusage(kind)
        print(role, "user+system CPU s", round(stats.ru_utime + stats.ru_stime, 3))


if __name__ == "__main__":
    main()
