"""Small allowlisted OJS route. Journal links are untrusted."""

import concurrent.futures as futures
import os
import re
from urllib.parse import urljoin, urlsplit

from lxml import html
from protego import Protego

from acquire import RUN, UA, Halt, Ledger, Redirect, Skip, now
from pmc import pdf_ok

HOSTS = {
    "e-journal.unair.ac.id": ["AMNT", "JEBIS", "JAKI", "JKL", "JIPK", "JBK"],
    "journal.ipb.ac.id": ["index.php/hayati", "index.php/jmht"],
    "journal.unnes.ac.id": ["journals/kreano", "journals/aaj", "journals/ajpesh", "journals/baej"],
    "journal.uii.ac.id": ["AJIM", "JSYH", "Abhats"],
    "journal.uny.ac.id": [
        "index.php/diksi",
        "index.php/elinvo",
        "index.php/acta-psychologia",
        "index.php/dimensia",
    ],
    "journal.ugm.ac.id": ["v3/jieb", "index.php/ijg", "index.php/ijc", "buletinpeternakan"],
    "ejournal.undip.ac.id": ["index.php/buloma", "index.php/bioma", "index.php/izumi"],
    "journal.uinjkt.ac.id": ["index.php/iqtishad", "index.php/dialektika", "index.php/al-fiziya"],
}


def safe(base, href):
    uri = urljoin(base, href)
    u = urlsplit(uri)
    if (
        u.scheme != "https"
        or u.netloc != urlsplit(base).netloc
        or u.query
        or u.fragment
        or not re.fullmatch(r"/[\w./-]+", u.path, re.ASCII)
    ):
        raise Skip("out of scope")
    return uri


def robots(db, host):
    path = RUN / (host + ".robots")
    if not path.exists():
        try:
            data, _ = db.get(
                host, "robots", "https://" + host + "/robots.txt", 500_000, delay=10, tries=1
            )
        except Skip as e:
            if "HTTP 404" not in str(e):
                raise
            data = b"# 404"
        if b"<html" in data.lower():
            raise Skip("robots interstitial")
        path.write_bytes(data)
    signals = path.read_text(errors="replace")
    if "content-signal:" in signals.lower():
        raise Skip("rights review")
    return Protego.parse(signals)


def pages(db, host):
    rb = robots(db, host)
    delay = max(6, rb.crawl_delay(UA) or 0)

    def read(uri, role, cap=1_500_000, hops=2):
        if not rb.can_fetch(uri, UA):
            raise Skip("robots exclusion")
        try:
            return db.get(uri, role, uri, cap, delay=delay, tries=1)
        except Redirect as e:
            target = safe(uri, str(e))
            if not hops or role != "issue" or not re.search(r"/issue/view/\d+/?$", target):
                raise Skip("redirect") from e
            return read(target, role, cap, hops - 1)
        except Skip as e:
            if any(
                k in str(e)
                for k in ["HTTP 401", "HTTP 403", "HTTP 429", "HTTP 5", "Timeout", "SSLError"]
            ):
                raise Halt(str(e)) from e
            raise

    for slug in HOSTS[host]:
        home = "https://" + host + "/" + slug
        uri = home + "/issue/current"
        path = RUN / (host + "-" + slug.replace("/", "_") + ".html")
        if not path.exists():
            try:
                body, _ = read(uri, "issue")
                path.write_bytes(body)
            except Skip as e:
                db.log(uri, "issue skip", e)
                continue
        doc = html.fromstring(path.read_bytes())
        ids = list(
            dict.fromkeys(h for h in doc.xpath("//a/@href") if re.search(r"/article/view/\d+/?$", h))
        )
        print(host, slug, len(ids), flush=True)
        for h in ids[:16]:
            if db.left < 70_000_000:
                return
            ref = urljoin(uri, h)
            if db.exists(ref):
                continue
            try:
                ref = safe(uri, h)
                if slug.split("/")[-1].lower() + "/article/view/" not in ref.lower():
                    raise Skip("different journal")
                data, lid = read(ref, "landing")
                page = html.fromstring(data)
                links = page.xpath('//meta[@name="citation_pdf_url"]/@content')
                if not links:
                    raise Skip("no pdf link")
                rights = page.xpath(
                    '//a[contains(@href,"creativecommons.org/licenses/")]/@href | //meta[contains(@content,"creativecommons.org/licenses/")]/@content'
                )
                cc = {
                    m[1]
                    for link in rights
                    if (m := re.match(r"https?://creativecommons.org/licenses/([a-z-]+/[0-9.]+)", link))
                }
                if len(cc) != 1 or not re.fullmatch(r"by(-sa)?/[234]\.0", next(iter(cc))):
                    raise Skip("rights " + ",".join(sorted(cc)))
                lic = "https://creativecommons.org/licenses/" + cc.pop() + "/"
                doi = page.xpath('//meta[@name="citation_doi"]/@content')
                if not doi or not doi[0].startswith("10."):
                    raise Skip("no DOI")
                link = safe(ref, links[0]).replace("/article/view/", "/article/download/")
                if not link.startswith(
                    ref.rstrip("/").replace("/article/view/", "/article/download/") + "/"
                ):
                    raise Skip("pdf link identity")
                pdf, pid = read(link, "pdf", 8_000_000)
                if not pdf_ok(pdf):
                    raise Skip("invalid PDF")
                db.save(ref, "landing", data, lid, lic, doi[0])
                db.save(ref, "pdf", pdf, pid, lic, doi[0])
                db.log(ref, "stored")
            except Skip as e:
                db.log(ref, "skip", e)
        db.log(uri, "issue", len(ids))


def run(db, host):
    try:
        pages(db, host)
        db.log(host + "#v2", "done")
    except (Skip, Halt) as e:
        db.log(host, "host stopped", e)


if __name__ == "__main__":
    os.umask(0o077)
    db = Ledger("ojs")
    print(now(), "start", flush=True)
    with futures.ThreadPoolExecutor(8) as pool:
        list(
            pool.map(
                lambda h: run(db, h),
                [
                    h
                    for h in HOSTS
                    if not db.exists(h + "#v2")
                    and not db.db.execute(
                        "select 1 from result where ref=? and state='host stopped'", (h,)
                    ).fetchone()
                ],
            )
        )
    print(now(), "finish", db.left)
