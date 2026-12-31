from io import BytesIO

import pytest
from reportlab.pdfgen.canvas import Canvas

from paper_eval.config import Settings
from paper_eval.extraction import Extraction, Page
from paper_eval.store import Store


def make_pdf(*texts, encrypt=None) -> bytes:
    output = BytesIO()
    canvas = Canvas(output, encrypt=encrypt, invariant=1)
    for text in texts:
        for index, line in enumerate(text.splitlines()):
            canvas.drawString(36, 750 - index * 19, line)
        canvas.showPage()
    canvas.save()
    return output.getvalue()


def document(*texts):
    return Extraction(
        pages=[Page(number=i, text=t, source="native") for i, t in enumerate(texts, 1)],
        extractor="test",
    )


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database=tmp_path / "test.db",
        ocr_pages=0,
        web_enabled=False,
        llm_url=None,
        llm_model=None,
        llm_key=None,
        api_key=None,
        extractor_url=None,
    )


@pytest.fixture
def store(settings):
    instance = Store(settings)
    instance.initialize()
    return instance
