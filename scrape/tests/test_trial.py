import hashlib
import random
from concurrent.futures import ThreadPoolExecutor

import pytest

from acquire import LOCAL, Halt, Ledger, Redirect, Skip, xml
from export import digest, verify
from ojs import safe
from pmc import pdf_ok, verified
from screen import STREAMS, TUPLE, fingerprint, outside, pct_error, run_cells
from screen import test_stat as recompute


@pytest.mark.parametrize(
    "href",
    [
        "http://journal.test/a",
        "//outside.test/article",
        "https://journal.test@elsewhere.test/",
        "/x?redirect=away",
        "/x#fragment",
        "https://journal.test:443/page",
    ],
)
def test_origin(href):
    with pytest.raises(Skip):
        safe("https://journal.test/issue/current", href)
    assert (
        safe("https://journal.test/issue/current", "/issue/view/3")
        == "https://journal.test/issue/view/3"
    )


def test_pdf():
    assert not pdf_ok(b"<html>login</html>")
    assert not pdf_ok(b"%PDF-\n")
    assert pdf_ok(b"%PDF-1.4\n%%EOF\n")


def test_xml_entities():
    article = xml(b'<!DOCTYPE a [<!ENTITY f SYSTEM "file:///etc/hostname">]><a>&f;</a>')
    assert article.text is None


def test_checksums():
    ref = "PMC123.1"
    data = b"published"
    url = (
        f"s3://pmc-oa-opendata/{ref}/{ref}.pdf?md5="
        + hashlib.md5(data, usedforsecurity=False).hexdigest()
    )
    meta = {"pdf_url": url}
    verified(meta, ref, "pdf", data)
    with pytest.raises(Skip):
        verified(meta, ref, "pdf", data + b"!")
    with pytest.raises(Skip):
        verified(meta, "PMC234.1", "pdf", data)


def test_restore_tamper(tmp_path):
    f = tmp_path / "object"
    f.write_bytes(b"original")
    m = tmp_path / "SHA256SUMS"
    m.write_text(digest(f) + "  object\n")
    root = digest(m)
    verify(tmp_path, root)
    f.write_bytes(b"tampered")
    with pytest.raises(ValueError):
        verify(tmp_path, root)
    m.write_text(digest(f) + "  object\n")
    with pytest.raises(ValueError):
        verify(tmp_path, root)


class Response:
    def __init__(self, status, data, length=None):
        self.status_code = status
        self.headers = {
            "Content-Length": str(len(data) if length is None else length),
            "Location": "/issue/view/3",
        }
        self.data = data
        self.raw = self

    def get(self, *a, **k):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self, n):
        assert n <= 1000
        return self.data[:n]


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    import acquire

    class Stub:
        def head_bucket(self, *a, **kw):
            pass

    monkeypatch.setattr(acquire, "client", Stub)
    monkeypatch.setattr(acquire, "RUN", tmp_path)
    db = Ledger("pmc")
    db.left = 1000
    yield db
    if hasattr(LOCAL, "session"):
        del LOCAL.session
    db.db.close()
    db.guard.close()


def test_reservations(ledger):
    def read(i):
        LOCAL.session = Response(200, b"x" * 100)
        try:
            ledger.get(str(i), "unit", "https://example.test/", 100, delay=0, tries=1)
            return True
        except Halt:
            return False

    with ThreadPoolExecutor(12) as pool:
        assert sum(pool.map(read, range(44))) == 10
    assert ledger.left == 0
    assert ledger.db.execute("select sum(charged) from fetch").fetchone()[0] == 1000


def test_ledger_oversize_redirect_and_short_read(ledger):
    for status, length, exc in [(200, 105, Skip), (302, 1, Redirect), (200, 20, Skip), (429, 0, Skip)]:
        LOCAL.session = Response(status, b"x", length)
        with pytest.raises(exc):
            ledger.get("a", "test", "https://example.test/", 100, delay=0, tries=1)
    assert ledger.left == 799
    assert ledger.db.execute("select count(*) from fetch").fetchone()[0] == 4


def test_pcts():
    assert pct_error(1, 8, "12") == pct_error(1, 8, "13") == 0
    assert pct_error(1, 8, "12.5") == 0
    assert pct_error(12, 10, "12") is None
    assert pct_error(2, 3, "67.0") == pytest.approx(1 / 3)
    assert pct_error(1, 3, "33.33") == 0


def test_intervals():
    assert outside("1.21", "1.22", "1.59") < 1e-10
    assert outside("1.3", "1.5", "1.7") > 0
    assert outside("-3", "-6", "-1") == 0
    assert outside("0.3", "0.4", "0.2") > 0


def test_stats():
    assert recompute(TUPLE.search("t(38) = 2.10, p = .042")) == []
    assert recompute(TUPLE.search("t(38) = 2.10, p = .021")) == []
    assert recompute(TUPLE.search("t(38) = 2.10, p = .004"))
    assert recompute(TUPLE.search("F(1,38) = 4.41, p = .042")) == []
    assert recompute(TUPLE.search("χ2(1) = 3.84, p = .05")) == []


def test_table_prints():
    a = ["a", "1.2", "3.7", "9.3", "5.5", "7.3", "8.3", "7.2"]
    b = ["b", "72.0", "83.0", "73.0", "55.0", "93.0", "37.0", "12.0"]
    assert fingerprint(a) == fingerprint(b) is not None
    b[-1] = "12.1"
    assert fingerprint(a) != fingerprint(b)
    assert fingerprint(a[:6]) is None


def test_rng():
    r = random.Random(42)
    rows = [["x", f"{r.random():.4f}"] for _ in range(8)]
    x = list(run_cells(rows))
    assert STREAMS[x[0][-1]] == ("python", 42, 4)
    rows[4][1] = "missing"
    assert not list(run_cells(rows))


def test_ratio_threshold():
    from screen import agreement

    assert agreement(("1.5", "1.2", "1.8"), "0.44") > 0
    assert agreement(("1.5", "1.2", "1.8"), "0.04") == 0
    assert agreement(("1.5", "1.0", "1.8"), "0.04") is None
    assert agreement(("1.5", "0.9", "1.8"), "0.05") is None
    assert agreement(("1.5", "0.9", "1.8"), "0.004") > 0


def test_ambiguous_digest():
    from evidence import resolve

    docs = {str(i): {"pdf": {"sha": "a" * 14 + str(i)}} for i in range(2)}
    with pytest.raises(ValueError):
        resolve("a" * 14, docs)
    with pytest.raises(ValueError):
        resolve("../out", docs)
    assert resolve("a" * 14 + "1", docs) == docs["1"]


def test_reject_external_entities_and_invalid_math():
    from screen import N

    assert not N.findall("n=15,000 participants")
    assert not N.findall("mean=40")
    assert N.findall("Total n=401, ages 50+") == ["401"]
    assert recompute(TUPLE.search("F(1,0) = 4.41, p = .042")) is None
    assert recompute(TUPLE.search("t(0) = 2.1, p = .042")) is None
