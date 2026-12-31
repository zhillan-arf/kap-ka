import shutil
from io import BytesIO

import pytest
from conftest import make_pdf
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from paper_eval.checks import deterministic
from paper_eval.extraction import ExtractionFailed, run_child


def fixture_figures():
    b = BytesIO()
    canvas = Canvas(b)
    im = Image.new("RGB", (90, 90), "white")
    ImageDraw.Draw(im).ellipse((24, 20, 46, 56), fill="navy")
    for scale in [1, 2]:
        canvas.drawImage(ImageReader(im), 100, 100, width=scale * 100, height=100)
        path = canvas.beginPath()
        for i, y in enumerate([1, 2, 4, 3, 1, 5, 2, 7, 8, 6, 11, 9]):
            (path.moveTo if i == 0 else path.lineTo)(30 + 10 * i, 5 * y * scale + 300 * scale)
        canvas.drawPath(path)
        canvas.line(0, 0, 20, 20)
        canvas.drawString(15, 780, "Paper with a graph")
        canvas.showPage()
    canvas.save()
    return b.getvalue()


def test_two_page_pdf(settings):
    doc = run_child(make_pdf("First page", "Second page"), settings)
    assert [p.text for p in doc.pages] == ["First page", "Second page"]


def test_features(settings):
    doc = run_child(fixture_figures(), settings)
    assert doc.pages[0].summary().images == 1 and doc.pages[0].summary().traces == 1
    _, findings, _ = deterministic(doc)
    assert [f.check_id for f in findings] == ["images", "traces"]
    assert findings[1].details["second_xy_scale"] == [1, 2]
    assert findings[1].details["second_xy_offset"] == [0, 0]
    assert findings[1].evidence[1].box == (30, 610, 140, 710)


def test_unsupported_and_over_budget(settings):
    for data, code in [
        (b"abc", "invalid_pdf"),
        (b"%PDF-1.2\ncorrupt\n%%EOF", "invalid_pdf"),
        (make_pdf("top secret", encrypt="secret"), "encrypted_pdf"),
        (make_pdf("one", "two"), "page_limit"),
    ]:
        with pytest.raises(ExtractionFailed) as exc:
            run_child(data, settings.model_copy(update={"max_pages": 1}))
        assert exc.value.code == code


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Needs tesseract with eng")
def test_scan_and_ocr_limit(settings):
    im = Image.new("RGB", (1000, 250), "white")
    ImageDraw.Draw(im).text(
        (30, 55), "RESEARCH PAPER", font=ImageFont.load_default(85), fill="black"
    )
    b = BytesIO()
    canvas = Canvas(b)
    for _ in range(2):
        canvas.drawImage(ImageReader(im), 20, 320, width=540, height=135)
        canvas.showPage()
    canvas.save()
    doc = run_child(b.getvalue(), settings.model_copy(update={"ocr_pages": 1}))
    assert doc.pages[0].source == "ocr" and "RESEARCH" in doc.pages[0].text.upper()
    assert doc.pages[1].source == "unreadable"


def test_ignore_non_data_paths_and_flat_images():
    # Call parser functions in-process only for programmatically generated controls.
    from paper_eval.pdf_child import parse

    stream = BytesIO()
    pdf = Canvas(stream, invariant=1)
    for index, variant in enumerate(
        ["straight", "reverse", "closed", "filled", "one_turn", "short"]
    ):
        path = pdf.beginPath()
        for i in range(16):
            x = 20 + 12 * i
            y = 8 * i if variant == "straight" else 4 * ((i * i + 5 * i + 3) % 19)
            if variant == "one_turn":
                y = 5 * abs(7 - i)
            if variant == "reverse" and i == 8:
                x -= 14
            if variant == "short":
                x = 20 + i
            (path.moveTo if i == 0 else path.lineTo)(x, 90 + index * 86 + y)
        if variant == "closed":
            path.close()
        pdf.drawPath(path, stroke=1, fill=int(variant == "filled"))
    for size in (48, 202):
        image = Image.new("RGB", (size, size), "lightgray")
        pdf.drawImage(ImageReader(image), 200, 80, width=100, height=100)
    pdf.showPage()
    pdf.save()
    data = parse(stream.getvalue(), 1, 0, "eng")
    assert data.pages[0].source == "unreadable"
    assert not data.pages[0].features and not data.warnings


def test_child_and_isolated_run_agree_on_synthetic_input(settings):
    from paper_eval.pdf_child import parse

    pdf = fixture_figures()
    assert run_child(pdf, settings) == parse(pdf, settings.max_pages, 0, "eng")


def test_ocr_failure_and_limited_feature_work_are_disclosed(monkeypatch):
    import subprocess

    from paper_eval import pdf_child

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("tesseract", 15)

    monkeypatch.setattr(pdf_child, "MAX_FEATURES", 1)
    monkeypatch.setattr(pdf_child.shutil, "which", lambda name: "/example")
    monkeypatch.setattr(
        pdf_child.subprocess, "check_output", lambda *args, **kwargs: b"Tesseract test"
    )
    monkeypatch.setattr(pdf_child, "ocr_page", timeout)
    doc = pdf_child.parse(fixture_figures(), 2, 1, "eng")
    assert len(doc.pages[0].features) == 1 and not doc.pages[1].features
    assert doc.pages[0].source == "native" and doc.pages[0].text == "Paper with a graph"
    assert any("figure object budget" in warning for warning in doc.warnings)
    assert any("OCR" in warning for warning in doc.warnings)


def test_oversized_extraction_cannot_be_returned(monkeypatch):
    from paper_eval import pdf_child

    monkeypatch.setattr(pdf_child, "MAX_CHARS", 32)
    with pytest.raises(SystemExit) as err:
        pdf_child.parse(make_pdf("Large enough to stop extraction." * 2), 1, 0, "eng")
    assert err.value.code == 5
