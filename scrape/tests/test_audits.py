import hashlib
import json

import pymupdf as fitz
import pypdfium2 as pdfium
import pytest

import notice_audit
from baseline_stats import complete_baseline, within
from pixel_check import check_page
from row_geometry import compare, native_lines
from spotcheck import part, select


def test_paired_coordinates_are_page_specific():
    anchor = {"page": 3, "box": [22.2, 310, 120, 345]}
    assert within(anchor, 3, [22, 55, 120.1, 90], 400)
    assert not within(anchor, 3, [22, 54, 120, 90], 400)
    assert not within(anchor, 4, [22, 55, 120, 90], 400)
    assert not within({"page": 3, "box": None}, 3, [22, 55, 120, 90], 400)
    with fitz.open() as pdf:
        page = pdf.new_page(width=250, height=400)
        page.draw_rect(fitz.Rect(22, 55, 120, 90), fill=(0, 0, 0))
        im = part(page, anchor["box"])
        assert im.getpixel((im.width // 2, im.height // 2)) == (0, 0, 0)
        page.set_rotation(90)
        with pytest.raises(ValueError, match="rotation"):
            part(page, anchor["box"])


def test_benchmark_inventory_and_selection(tmp_path):
    rows = [
        {
            "sha": hashlib.sha256(str(i).encode()).hexdigest(),
            "findings": [{"check_id": "regions", "id": n} for n in range(2)],
        }
        for i in range(10)
    ]
    docs = {r["sha"][:14]: r for r in rows}

    def save(subset):
        (tmp_path / "checks.jsonl").write_text("".join(json.dumps(r) + "\n" for r in subset))

    save(rows[:-1])
    with pytest.raises(ValueError, match="incomplete"):
        complete_baseline(tmp_path, docs)
    save(rows + rows[:1])
    with pytest.raises(ValueError, match="unexpected"):
        complete_baseline(tmp_path, docs)
    save(reversed(rows))
    replay = complete_baseline(tmp_path, docs)
    assert select(replay, "regions", 5) == select(docs, "regions", 5)
    assert [r[2]["id"] for r in select(replay, "regions", 5)] == [0] * 5
    assert not select(replay, "images", 5)


def test_notice_checksum_and_reverse_link(tmp_path, monkeypatch):
    xml = b"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><front>
    <related-article xlink:href="10.123/example"/></front><body><p>Changed.</p></body></article>"""
    monkeypatch.setattr(notice_audit, "ROOT", tmp_path)
    monkeypatch.setattr(notice_audit, "index", lambda: {"PMC20": {"pdf": {"doi": "10.123/Example"}}})
    row = {"state": "saved", "ref": "PMC20", "notice": "PMC25", "requests": []}
    for ext, content in [("json", b"{}"), ("xml", xml)]:
        (tmp_path / f"PMC25.{ext}").write_bytes(content)
        row["requests"].append({"sha256": hashlib.sha256(content).hexdigest(), "reserved": 500})
    (tmp_path / "receipts.jsonl").write_text(json.dumps(row) + "\n")
    notice_audit.inspect()
    found = json.loads((tmp_path / "contexts.jsonl").read_text())
    assert found["back"] and found["text"] == "Changed."
    (tmp_path / "PMC25.xml").write_bytes(xml + b" ")
    with pytest.raises(ValueError, match="changed notice"):
        notice_audit.inspect()


@pytest.mark.parametrize("scale", [1.5, 2.0])
@pytest.mark.parametrize("mode,expected", [(0, "changed"), (3, "unchanged")])
def test_hidden_and_visible_text_are_distinct(scale, mode, expected):
    quote = "N 102.8 13.6 12 45 76 33"
    with fitz.open() as pdf:
        page = pdf.new_page(width=260, height=300)
        page.insert_text((15, 30), quote)
        page.insert_text((15, 80), quote, render_mode=mode)
        data = pdf.tobytes()
    with pdfium.PdfDocument(data) as doc:
        page = doc[0]
        first, second = ("line 1", quote), ("line 2", quote)
        for _ in range(2):
            observed = check_page(page, [first, second], scale)
            assert observed == {first: "changed", second: expected}


def test_row_matching_uses_all_printed_digit_positions():
    assert list(native_lines(" \r\nOne 3\x0045\n6")) == [("One 345", [7, 9, 10]), ("6", [12])]
    a = {"locator": "line 1", "quote": "45.3", "page": 1}
    b = {**a, "locator": "line 2"}

    def boxes(_):
        return {
            ("line 1", "45.3"): [(10, 11, 12, 13)] * 3,
            ("line 2", "45.3"): [(10, 11, 12, 13)] * 2 + [(11.1, 11, 12, 13)],
        }

    assert compare(a, b, boxes) == ("different location", 1.1)
    assert compare(a, b, boxes, tol=1.5) == ("same location", 1.1)
    assert compare(a, {**b, "quote": "45.4"}, boxes) == ("different digit stream", None)
    assert compare(a, {**b, "locator": "line 3"}, boxes) == ("unmapped", None)
