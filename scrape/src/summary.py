"""Audit discovery, acceptance and document quality, grouped by source."""

import csv
import datetime as dt
import json
import re
import statistics as st
import urllib.parse as url
from collections import Counter, defaultdict
from pathlib import Path

from corpus import DATA, OUT, index, lines


def desc(xs):
    xs = sorted(xs)
    return (
        [
            len(xs),
            round(sum(xs), 3),
            round(st.mean(xs), 3),
            *[xs[(len(xs) * n - 1) // 100] for n in (50, 90, 95, 99, 100)],
        ]
        if xs
        else []
    )


def issns(line):
    return set(re.findall(r"[0-9]{4}-[0-9]{3}[0-9X]", line.upper()))


def catalogue():
    path = Path(__file__).resolve().parents[2] / "handoff/docs/JOURNAL_CATALOG.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    with path.with_suffix(".txt").open() as f:
        txt = list(
            csv.reader((s for s in f if not s.startswith("#")), delimiter="\t", quoting=csv.QUOTE_NONE)
        )
    print(
        "CSV/TXT rows and strict same-order equal rows",
        len(rows),
        len(txt),
        sum(list(r.values()) == t for r, t in zip(rows, txt, strict=False)),
    )
    print("catalogue", Counter(r["rank_or_source"] for r in rows))
    print(
        "positive rows,total",
        sum(int(r["pdf_count"] or 0) > 0 for r in rows),
        sum(int(r["pdf_count"] or 0) for r in rows),
    )
    hosts = Counter(r["host"] for r in rows if r["host"] and r["host"] != "-")
    print(
        "hosts, top-10 share", len(hosts), sum(v for k, v in hosts.most_common(10)) / sum(hosts.values())
    )
    print(
        "plain http, missing url",
        sum(r["ojs_base_url"].startswith("http:") for r in rows),
        sum(r["ojs_base_url"] in ("", "-") for r in rows),
    )
    groups = defaultdict(set)
    for r in rows:
        groups[r["section"]] |= issns(r["issn"])
    print("literal ISSN overlap", len(groups["SINTA"] & groups["OA_INTL"]))
    return groups


def quality(samples, groups):
    print("METRIC n, sum, mean, p50, p90, p95, p99, max (nearest rank)")
    for k in (
        "size",
        "bytes_total",
        "page_count",
        "chars",
        "sparse",
        "placements",
        "cpu",
        "xml_bytes",
        "body_chars",
        "tables",
        "structured",
        "figures",
        "supp",
        "references",
    ):
        v = [d[k] for d in samples if k in d and d[k] is not None]
        if v:
            print(k, desc(v), "positive", sum(x > 0 for x in v))
    print("language", Counter(d["lang"] for d in samples))
    print(
        "errors",
        Counter(d["error"] for d in samples),
        "repaired",
        sum(bool(d["repaired"]) for d in samples),
        "image skip pages",
        sum(d["skips"] for d in samples),
        "low text",
        sum(d["chars"] < 500 * (d["page_count"] or 1) for d in samples),
    )
    print(
        "doi count, unique, in PDF",
        sum(bool(d["doi"]) for d in samples),
        len({d["doi"].lower() for d in samples if d["doi"]}),
        sum(d["doi_visible"] for d in samples),
    )
    print(
        "DOI differs XML",
        sum("doi_xml" in d and d["doi_xml"].lower() != (d["doi"] or "").lower() for d in samples),
    )
    print("license", Counter(d["license"] for d in samples))
    print("related (doc counts)", Counter(k for d in samples for k in set(d.get("related", []))))
    print("any related", sum(bool(d.get("related")) for d in samples))
    journals = Counter(d["journal"].casefold() for d in samples)
    print("casefold journals", len(journals), journals.most_common(10))
    print(
        "catalog ISSN any",
        Counter(tuple(k for k, v in groups.items() if v & issns(" ".join(d["issn"]))) for d in samples),
    )
    print(
        "concentration top 1% of PDFs",
        sum(sorted(d["size"] for d in samples)[-max(len(samples) // 100, 1) :])
        / sum(d["size"] for d in samples),
    )
    print("pdf > 5MB,10MB", *[sum(d["size"] > n for d in samples) for n in [5e6, 10e6]])
    print("3.5TB same mix titles", int(3.5e12 / st.mean(d["bytes_total"] for d in samples)))
    print(
        "JATS >=1 structured table and figure",
        sum(d.get("structured", 0) > 0 and d.get("figures", 0) > 0 for d in samples),
    )


def audit(lane, samples):
    fetch = list(lines(DATA / f"{lane}-fetch.jsonl"))
    results = list(lines(DATA / f"{lane}-result.jsonl"))
    t0 = min(dt.datetime.fromisoformat(r["stamp"]) for r in fetch)
    t1 = max(dt.datetime.fromisoformat(r["stamp"]) for r in results)
    duration = (t1 - t0).total_seconds()
    print("window", t0, t1, duration, "s. MB/s", sum(d["bytes_total"] for d in samples) / duration / 1e6)
    print(
        "charged",
        len(fetch),
        sum(r["charged"] for r in fetch),
        "saved",
        sum(d["bytes_total"] for d in samples),
    )
    print(
        "status",
        Counter(r["status"] for r in fetch),
        "notes",
        Counter(r["note"][:24] for r in fetch if r["note"]).most_common(15),
    )
    for role in sorted({r["role"] for r in fetch}):
        req = [r for r in fetch if r["role"] == role]
        print(
            role,
            Counter(r["status"] for r in req),
            desc([r["seconds"] for r in req if r["status"] == 200]),
            "charged",
            sum(r["charged"] for r in req),
        )
    print("states", len(results), Counter(r["state"] for r in results))
    if lane == "ojs":
        print("skip reasons", Counter(r["detail"][:36] for r in results if r["state"] == "skip"))
        for host in sorted({url.urlsplit(r["url"]).hostname for r in fetch}):
            print(
                host,
                "issue landing pdf requests, stored",
                *[
                    sum(url.urlsplit(r["url"]).hostname == host and r["role"] == k for r in fetch)
                    for k in ["issue", "landing", "pdf"]
                ],
                sum(url.urlsplit(d["ref"]).hostname == host for d in samples),
            )
    else:
        frame = {
            r["pmcid"]: r
            for p in (DATA / "discovery").glob("epmc-*.json")
            for r in json.loads(p.read_bytes())["resultList"]["result"]
            if r.get("pmcid")
        }
        print(
            "frame",
            len(frame),
            "year",
            sorted(Counter(frame[d["ref"]]["firstPublicationDate"][:4] for d in samples).items()),
        )
        print("abstract", sum("abstract" in r.get("pubType", "").lower() for r in frame.values()))
        for token in ["cancer|carcinoma|oncolog|neoplasm|tumou?r", "alzheimer", "indonesia"]:
            print(token, "title-only", sum(bool(re.search(token, d["title"], re.I)) for d in samples))
        print("EPMC cited by", desc([frame[d["ref"]]["citedByCount"] for d in samples]))


def main():
    docs = list(lines(OUT / "profile.jsonl"))
    items = index()
    assert {d["ref"]: d["sha"] for d in docs} == {
        ref: roles["pdf"]["sha"] for ref, roles in items.items()
    }
    groups = catalogue()
    print(
        "total",
        len(docs),
        "objects",
        sum(len(roles) for roles in items.values()),
        "unique",
        len({v["sha"] for roles in items.values() for v in roles.values()}),
    )
    for lane in ["pmc", "ojs"]:
        print("---", lane)
        samples = [d for d in docs if d["lane"] == lane]
        quality(samples, groups)
        if (DATA / f"{lane}-fetch.jsonl").exists():
            audit(lane, samples)
    print(
        "repeated DOI (nonempty)",
        [(k, v) for k, v in Counter(d["doi"].lower() for d in docs if d["doi"]).items() if v > 1][:20],
    )
    print("derived bytes", sum(p.stat().st_size for p in (OUT / "pages").glob("*.gz")))


if __name__ == "__main__":
    main()
