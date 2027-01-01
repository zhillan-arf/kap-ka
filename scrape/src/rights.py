"""Offline article-level rights and version signals. Routes items for human checks only."""

import json
import os
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from urllib.parse import urlsplit

from lxml import html

from corpus import OUT, file_for, index, jats, lines, read_pdf, text

CC = re.compile(r"^/(licenses/by(?:-[a-z-]+)?|publicdomain/zero)/([1-4]\.\d)(?:/|$)")
XLINK = "{http://www.w3.org/1999/xlink}href"
ALI = "{http://www.niso.org/schemas/ali/1.0/}license_ref"


def normalize(uri):
    loc = urlsplit(uri.strip().lower())
    if loc.hostname not in ("creativecommons.org", "www.creativecommons.org"):
        return ""
    match = CC.match(loc.path)
    if not match:
        return ""
    family = match[1].split("/")[-1]
    return ("cc0" if family == "zero" else family) + "/" + match[2]


def rights(rows):
    pdf = rows["pdf"]
    result = {"id": pdf["sha"][:14], "lane": pdf["lane"], "source": pdf["license"]}
    if "xml" in rows:
        xml = jats(rows)
        meta = xml.find("./front/article-meta")
        # Article-level links only. Inline links may license the data or third-party elements.
        values = []
        for el in meta.findall("./permissions/license"):
            values.extend([el.get(XLINK, "")] + [text(v) for v in el.iter(ALI)])
        normalized = sorted({k for u in values if (k := normalize(u))})
        expect = {"CC BY": "by", "CC0": "cc0"}[pdf["license"]]
        families = {u.split("/")[0] for u in normalized}
        result.update(
            codes=normalized,
            other=[u for u in values if u and not normalize(u)],
            match=("no URI" if not families else "single family" if families == {expect} else "check"),
            related=[e.get("related-article-type") for e in meta.iter("related-article")],
        )
    else:
        doc = html.fromstring(file_for(rows["landing"]).read_bytes())
        links = doc.xpath("//a[@href]/@href|//meta[@content]/@content")
        canonical = sorted({v for u in links if (v := normalize(u))})
        marked = doc.xpath(
            '//*[@rel="license"]/@href | //meta[@name="DC.rights" or @name="citation_license"]/@content'
        )
        pages = read_pdf(pdf)["pages"]
        firstlast = " ".join((pages[0] + " " + pages[-1]).lower().split())
        result.update(
            codes=canonical,
            explicit=sorted(set(marked)),
            match=("page matches" if canonical == [normalize(pdf["license"])] else "check"),
            cc_words=bool(re.search(r"creative commons|cc by|/licenses/", firstlast)),
        )
    return result


def main():
    os.umask(0o077)
    associated = list(index().values())
    with ProcessPoolExecutor(5) as pool, (OUT / "rights.jsonl").open("w") as f:
        for item in pool.map(rights, associated, chunksize=10):
            print(json.dumps(item, ensure_ascii=False), file=f)
    entries = list(lines(OUT / "rights.jsonl"))
    for lane in ("pmc", "ojs"):
        items = [v for v in entries if v["lane"] == lane]
        print(lane, len(items), Counter(v["match"] for v in items))
        print(Counter(tuple(v["codes"]) for v in items).most_common(12))
        if lane == "pmc":
            print("other URI", sum(bool(v["other"]) for v in items))
            print(
                "forward correction or concern",
                sum(
                    bool({"correction-forward", "expression-of-concern"}.intersection(v["related"]))
                    for v in items
                ),
            )
        else:
            print("rel=license or named rights metadata", sum(bool(v["explicit"]) for v in items))
            print("first/last CC words", sum(v["cc_words"] for v in items))


if __name__ == "__main__":
    main()
