"""Exercise the PDF service and the worker side of its untrusted response boundary."""

import asyncio
import subprocess

import httpx
import pytest
from conftest import document, make_pdf
from fastapi.testclient import TestClient
from pydantic import ValidationError

from paper_eval import extraction, extractor_api
from paper_eval.config import MIB, Settings
from paper_eval.extraction import ExtractionFailed, extract, run_child

PDF = make_pdf("Synthetic manuscript with embedded text.")
ENDPOINT = "http://extractor:8011/extract"


def test_internal_service(settings, monkeypatch):
    monkeypatch.setattr(extractor_api, "settings", settings.model_copy(update={"max_pdf_mb": 1}))
    with TestClient(extractor_api.app) as client:
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/health").status_code == 200
        assert client.post("/extract", content=PDF).json()["pages"][0]["source"] == "native"
        invalid = client.post("/extract", content=b"invalid")
        assert invalid.status_code == 422 and invalid.headers["x-extraction-error"] == "invalid_pdf"
        assert client.post("/extract", content=b"x" * (MIB + 1)).status_code == 413
        monkeypatch.setattr(extractor_api, "slot", asyncio.Semaphore(0))
        assert client.post("/extract", content=PDF).status_code == 503


def remote(monkeypatch, settings, response):
    def respond(request):
        assert str(request.url) == ENDPOINT and request.method == "POST"
        assert request.content == PDF
        assert request.headers["Content-Type"] == "application/pdf"
        assert "authorization" not in request.headers and "cookie" not in request.headers
        if isinstance(response, Exception):
            raise response
        return response

    client = httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=True)

    def factory(*, timeout, trust_env):
        assert timeout == settings.extraction_timeout + 10 and not trust_env
        return client

    monkeypatch.setattr(extraction.httpx, "Client", factory)
    return extract(PDF, settings.model_copy(update={"extractor_url": ENDPOINT, "max_pages": 1}))


def test_remote_success(monkeypatch, settings):
    doc = document("Paper text")
    actual = remote(monkeypatch, settings, httpx.Response(200, json=doc.model_dump()))
    assert actual == doc


@pytest.mark.parametrize(
    "response,code",
    [
        (httpx.Response(422, headers={"X-Extraction-Error": "encrypted_pdf"}), "encrypted_pdf"),
        (httpx.Response(422, headers={"X-Extraction-Error": "untrusted"}), "extractor_unavailable"),
        (httpx.Response(503), "extractor_unavailable"),
        (
            httpx.Response(307, headers={"Location": "https://untrusted.invalid/"}),
            "extractor_unavailable",
        ),
        (httpx.ReadTimeout("private data"), "extractor_unavailable"),
        (httpx.Response(200, json={"extractor": "bad", "pages": []}), "extractor_unavailable"),
        (httpx.Response(200, json=document("one", "two").model_dump()), "page_limit"),
    ],
)
def test_remote_errors_do_not_escape_boundary(monkeypatch, settings, response, code):
    with pytest.raises(ExtractionFailed) as err:
        remote(monkeypatch, settings, response)
    assert err.value.code == code
    assert "private" not in str(err.value)


@pytest.mark.parametrize("malformed", ["box", "points", "order", "warning", "bytes", "encoding"])
def test_remote_untrusted_data(monkeypatch, settings, malformed):
    data = document("One page").model_dump()
    page = data["pages"][0]
    feature = {"box": [0, 0, 100, 50], "points": 14, "sha256": "a" * 64, "kind": "trace"}
    page["features"] = [feature]
    headers = {}
    if malformed == "box":
        feature["box"][2] = 0
    if malformed == "points":
        feature["points"] = 10**9
    if malformed == "order":
        page["number"] = 2
    if malformed == "warning":
        data["warnings"] = ["X" * 500]
    if malformed == "bytes":
        monkeypatch.setattr(extraction, "MAX_RESULT_BYTES", 10)
    if malformed == "encoding":
        headers["Content-Encoding"] = "untrusted"
    with pytest.raises(ExtractionFailed) as err:
        remote(monkeypatch, settings, httpx.Response(200, json=data, headers=headers))
    assert err.value.code == (
        "extraction_limit" if malformed == "bytes" else "extractor_unavailable"
    )


def test_child_timeout_and_environment_isolation(monkeypatch, settings):
    def timeout(command, **kwargs):
        assert "-I" in command and "paper_eval.pdf_child" in command
        assert not any(key.startswith("EVAL_") for key in kwargs["env"])
        assert kwargs["timeout"] == settings.extraction_timeout
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(extraction.subprocess, "run", timeout)
    with pytest.raises(ExtractionFailed) as err:
        run_child(PDF, settings)
    assert err.value.code == "extraction_limit"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"api_key": "sensitive"},
        {"llm_model": "example", "llm_url": "http://user:sensitive@host/"},
        {"llm_model": "example", "llm_url": "https://host/?secret=sensitive"},
        {"llm_url": "http://host/", "llm_model": None, "llm_key": "sensitive"},
        {"extractor_url": "http://host/#sensitive"},
        {"ocr_languages": "eng;sensitive"},
    ],
)
def test_configuration_errors_hide_secret_values(kwargs):
    with pytest.raises(ValidationError) as err:
        Settings(**kwargs)
    assert "sensitive" not in str(err.value)
