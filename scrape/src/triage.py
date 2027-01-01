"""Offline denominator and triage audit. Keep identifiers and snippets in private storage."""

import json
import os
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from corpus import OUT, file_for, index, jats, lines, read_pdf, text
from screen import TUPLE, clean, test_stat, uncertainty

TABULAR = {".xlsx", ".xls", ".csv", ".tsv"}
DEPOSITS = re.compile(r"\b(?:NCT|ISRCTN|ACTRN|UMIN)\d{7,16}\b|\b20\d\d/ET\d{6}\b", re.I)


def split_df(m):
    """Candidate separator displaced by one character, as in F(21,000) vs F(2,1000)."""
    family, df1, df2, x, p = m.groups()
    if family.lower() != "f" or len(df1) < 2 or len(df2) != 3:
        return None
    corrected = TUPLE.fullmatch(f"F({df1[:-1]}, {df1[-1]}{df2}) = {x}, p = {p}")
    if corrected and test_stat(corrected) == []:
        return corrected.group()
    return None


def flips(m, intervals):
    p = float(m[5])
    eps = uncertainty(m[5])
    return bool(intervals) and (
        (p + eps < 0.05 and all(lo > 0.05 for lo, hi in intervals))
        or (p - eps > 0.05 and all(hi < 0.05 for lo, hi in intervals))
    )


def stats(k, rows):
    # Repeat the initial scope, grouping printed tuples across all occurrences.
    blocks = [(f"p{i}", " ".join(pg.split())) for i, pg in enumerate(read_pdf(rows["pdf"])["pages"], 1)]
    media = Counter()
    if "xml" in rows:
        meta = json.loads(file_for(rows["json"]).read_bytes())
        media.update(
            PurePosixPath(urlsplit(u).path).suffix.lower() for u in meta.get("media_urls") or []
        )
        paragraphs = jats(rows).xpath(
            "./front/article-meta/abstract//p|./body//p[not(ancestor::table-wrap)]"
        )
        blocks.extend((f"xml{i}", text(el)) for i, el in enumerate(paragraphs, 1))
    hits = {}
    for label, block in blocks:
        for m in TUPLE.finditer(clean(block)):
            ivs = test_stat(m)
            if ivs is None:
                continue
            key = (m[1].lower(), *m.groups()[1:])
            item = hits.setdefault(
                key,
                {
                    "id": k,
                    "as_printed": m.group(),
                    "locations": [],
                    "mismatch": bool(ivs),
                    "p_bands_if_mismatch": ivs,
                    "flip": flips(m, ivs),
                    "check_separator": split_df(m) if ivs else None,
                },
            )
            item["locations"].append(label)
    return k, media, list(hits.values())


def cooccurrence(pairs, docs):
    # Signals for review only. Some identifiers will refer to a parent study or comparator.
    def keys(k):
        xml = jats(docs[k])
        authors = {
            text(x).casefold()
            for x in xml.xpath("./front/article-meta/contrib-group/contrib/name/surname")
        }
        return {m[0] for m in DEPOSITS.finditer(text(xml.find("body")))}, authors

    for pair, n in pairs.items():
        (a, au), (b, bu) = map(keys, pair)
        yield {
            "pair": pair,
            "key_count": n,
            "possible_shared_ids": sorted(a & b),
            "shared_surnames": len(au & bu),
        }


def main():
    os.umask(0o077)
    docs = {v["pdf"]["sha"][:14]: v for v in index().values()}
    groups = Counter()
    for item in lines(OUT / "matches.jsonl"):
        if item["kind"] == "row" and item["cross"]:
            groups[tuple(sorted({m[0] for m in item["members"]}))] += 1
    pairs = list(cooccurrence({pair: n for pair, n in groups.items() if len(pair) == 2}, docs))
    print(
        "cross-row pairs, groups, possible shared record IDs",
        len(pairs),
        sum(p["key_count"] for p in pairs),
        sum(bool(p["possible_shared_ids"]) for p in pairs),
    )
    (OUT / "cohorts.json").write_text(json.dumps(pairs, indent=2))
    counts = Counter()
    documents = Counter()
    tab_count = 0
    by_type = Counter()
    stats_all = []
    with ProcessPoolExecutor(5) as pool, (OUT / "stat_checks.jsonl").open("w") as f:
        for _k, media, entries in pool.map(stats, docs, docs.values(), chunksize=10):
            counts.update(media)
            documents.update(media.keys())
            if TABULAR.intersection(media):
                tab_count += 1
            if media:
                by_type["with_media"] += 1
            for x in entries:
                x["both"] = any(loc.startswith("p") for loc in x["locations"]) and any(
                    loc.startswith("xml") for loc in x["locations"]
                )
                stats_all.append(x)
                print(json.dumps(x, ensure_ascii=False), file=f)
    print("file extensions", counts.most_common(12))
    print("articles", documents.most_common(12))
    print(
        "any media",
        by_type["with_media"],
        "total links",
        counts.total(),
        "tabular links",
        sum(counts[k] for k in TABULAR),
        "tabular papers",
        tab_count,
    )
    (OUT / "media.json").write_text(
        json.dumps(
            dict(
                links=counts,
                articles=documents,
                tabular_papers=tab_count,
                with_media=by_type["with_media"],
            ),
            indent=2,
            sort_keys=True,
        )
    )
    for gate in [None, "mismatch", "flip"]:
        subset = [v for v in stats_all if not gate or v[gate]]
        print(
            gate or "all",
            "hits",
            sum(len(v["locations"]) for v in subset),
            "distinct-by-paper",
            len(subset),
            "papers",
            len({v["id"] for v in subset}),
            "both formats",
            sum(v["both"] for v in subset),
            "alternative df",
            sum(bool(v["check_separator"]) for v in subset),
        )
    for cls in ["percent", "interval", "frac", "null_p", "tuple"]:
        rows = [v for v in lines(OUT / "leads.jsonl") if v["test"] == cls]
        top = Counter(v["id"] for v in rows)
        print(
            cls,
            "top paper, top five, all hits",
            top.most_common(1)[0][1],
            sum(n for k, n in top.most_common(5)),
            len(rows),
        )
    print("papers across any numeric leads", len({v["id"] for v in lines(OUT / "leads.jsonl")}))


if __name__ == "__main__":
    main()
