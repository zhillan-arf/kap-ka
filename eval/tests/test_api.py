import hashlib
import json
from pathlib import Path

import pytest
from conftest import make_pdf
from fastapi.testclient import TestClient
from pydantic import SecretStr

from paper_eval.api import create_app
from paper_eval.models import Report, Subject
from paper_eval.store import Store
from paper_eval.worker import run_once

PDF = make_pdf("An experiment reported a difference of t(38) = 2.10, p = .004 in the first cohort.")
KEY = "example-test-credential-for-local-development"


def submit(c, metadata=None, data=PDF, media="application/pdf"):
    return c.post(
        "/v1/sessions",
        files={"file": ("../../unsafe.pdf", data, media)},
        data={
            "metadata": json.dumps(metadata if metadata is not None else {"subject": "psychology"})
        },
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def test_session_round_trip_and_provenance(client, settings):
    store = Store(settings)
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 503
    res = submit(
        client,
        {
            "subject": "Psychology",
            "title": "<script>![click](http://example.org)",
            "version": "author-2",
        },
    )
    assert res.status_code == 202 and res.headers["cache-control"] == "no-store"
    value = res.json()
    path = res.headers["location"]
    assert value["state"] == "queued" and path.endswith("/" + value["session_id"])
    assert client.get(path).json() == value
    assert client.get(path + "/report").status_code == 409
    assert client.get(path + "/report.md").status_code == 409
    assert run_once(store, "test")
    assert client.get("/health/ready").status_code == 200
    assert client.get(path).json()["verdict"] == "review_required"
    raw = client.get(path + "/report")
    assert raw.status_code == 200
    report = Report.model_validate(raw.json())
    assert report.metadata.subject == Subject.PSYCHOLOGY
    assert report.document.sha256 == hashlib.sha256(PDF).hexdigest()
    assert len(report.document.pages[0].text_sha256) == 64
    assert set(report.stage_ms) == {"extracting", "checking", "references", "reviewing"}
    assert all(ms >= 0 for ms in report.stage_ms.values())
    assert report.tool_versions["scipy"] and report.review.system_prompt_sha256 is None
    assert report.review.model is None and not report.public_records
    assert len(report.findings) == 1
    assert report.findings[0].evidence[0].page == 1
    assert report.conduct == "not_assessed" and report.human_review_required
    assert value["session_id"] not in raw.text
    md = client.get(path + "/report.md")
    assert md.headers["content-type"].startswith("text/markdown")
    assert "statistics-1" in md.text and "PDF p. 1" in md.text
    assert "No validated subject assessment" in md.text and "Study map" in md.text
    assert "<script>" not in md.text and "![click]" not in md.text
    assert client.delete(path).status_code == 204
    for suffix in ("", "/report", "/report.md"):
        assert client.get(path + suffix).status_code == 404
    assert client.delete(path).status_code == 404


def test_no_model_no_assurance(client, store):
    path = submit(
        client, data=make_pdf("The text supports no particular automated numeric comparison.")
    ).headers["location"]
    assert run_once(store, "test")
    report = client.get(path + "/report").json()
    assert report["verdict"] == "insufficient_evidence"
    assert not report["findings"] and report["checks"][-1]["status"] == "skipped"


def test_empty_pdf_page_coverage(client, store):
    path = submit(client, data=make_pdf("")).headers["location"]
    assert run_once(store, "test")
    report = client.get(path + "/report").json()
    assert report["document"]["pages"][0]["source"] == "unreadable"
    assert report["checks"][0]["status"] == "incomplete"
    assert report["verdict"] == "insufficient_evidence"
    assert "No readable text on PDF pages 1" in client.get(path + "/report.md").text


def test_async_failure_and_unknown_session(client, store):
    path = submit(client, data=b"%PDF-2.0\nnot a PDF\n%%EOF").headers["location"]
    assert run_once(store, "test")
    assert client.get(path).json()["error"] == "invalid_pdf"
    assert client.get(path + "/report").status_code == 409
    assert client.get("/v1/sessions/missing/report").status_code == 404


@pytest.mark.parametrize(
    "meta",
    [
        {},
        {"subject": "law"},
        {"subject": None},
        {"subject": "physics", "version": ""},
        {"subject": "biology", "allow_online": True},
        {"subject": "physics", "allow_online": "true", "publication_status": "published"},
        {"subject": "physics", "allow_online": True, "publication_status": "published"},
        {"subject": "medicine", "doi": "https://example.com/file"},
        {"subject": "education", "llm_url": "http://example.com"},
    ],
)
def test_validation(client, meta):
    res = submit(client, meta)
    assert res.status_code == 422
    assert "example.com" not in res.text


def test_seven_subjects(client):
    docs = client.get("/openapi.json").json()
    assert docs["openapi"].startswith("3.1")
    data = client.get("/v1/subjects").json()
    assert sorted(x["subject"] for x in data) == sorted(
        docs["components"]["schemas"]["Subject"]["enum"]
    )
    assert len(data) == len({x["sha256"] for x in data}) == 7
    assert all(
        len(x["criteria"]) == 9 and submit(client, {"subject": x["subject"]}).status_code == 202
        for x in data
    )


def test_deployment_contract_in_sync(settings):
    app = create_app(settings.model_copy(update={"api_key": SecretStr(KEY)}))
    path = Path(__file__).resolve().parents[1] / "docs" / "api.openapi.json"
    schema = json.loads(path.read_text())
    assert schema == app.openapi() and KEY not in path.read_text()
    for route, methods in schema["paths"].items():
        for method in methods.values():
            assert bool(method.get("security")) == route.startswith("/v1/")


def test_request_formats(client):
    assert submit(client, data=b"").status_code == 422
    assert submit(client, media="text/plain").status_code == 415
    assert client.post("/v1/sessions", json={"subject": "biology"}).status_code == 415
    assert client.post("/v1/sessions", files={"file": ("a.pdf", PDF)}).status_code == 422
    assert (
        client.post(
            "/v1/sessions", files=[("file", ("a.pdf", PDF)), ("file", ("b.pdf", PDF))]
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/v1/sessions", data={"metadata": "x" * 20_000}, files={"file": ("a.pdf", PDF)}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/v1/sessions", data={"metadata": "{"}, files={"file": ("a.pdf", PDF)}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/v1/sessions", headers={"content-type": "multipart/form-data"}, content=b"x"
        ).status_code
        == 400
    )


def test_upload_and_backpressure(settings):
    settings = settings.model_copy(update={"max_pdf_mb": 1, "max_pending": 1})
    with TestClient(create_app(settings)) as c:
        assert submit(c, data=b"x" * 1_048_577).status_code == 413
        assert submit(c, data=b"x" * 2_000_000).status_code == 413
        chunked = c.post(
            "/v1/sessions",
            headers={"content-type": "multipart/form-data; boundary=d"},
            content=iter([b"x" * 800000, b"x" * 800000]),
        )
        assert chunked.status_code == 413
        assert submit(c).status_code == 202
        busy = submit(c)
        assert busy.status_code == 503 and busy.headers["retry-after"]


def test_auth_precedes_upload(settings):
    with TestClient(create_app(settings.model_copy(update={"api_key": SecretStr(KEY)}))) as c:
        assert c.get("/health/live").status_code == 200
        assert c.get("/v1/subjects").status_code == 401
        assert c.post("/v1/sessions", content=b"not a file").status_code == 401
        assert (
            c.get("/v1/sessions/unknown", headers={"Authorization": "Bearer wrong"}).status_code
            == 401
        )
        c.headers.update({"Authorization": "Bearer " + KEY})
        path = submit(c).headers["location"]
        assert c.get(path).status_code == 200
        del c.headers["Authorization"]
        assert c.get(path + "/report").status_code == 401
        assert c.delete(path).status_code == 401
        assert KEY not in c.get("/openapi.json").text


def test_admission_limits_uploads_while_polling_remains_available(settings, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    entered, release = threading.Event(), threading.Event()
    enqueue = Store.enqueue

    def slow_enqueue(store, metadata, pdf):
        entered.set()
        assert release.wait(10)
        return enqueue(store, metadata, pdf)

    settings = settings.model_copy(update={"max_pdf_mb": 64})
    with TestClient(create_app(settings)) as client, ThreadPoolExecutor(max_workers=1) as pool:
        existing = submit(client).headers["location"]
        monkeypatch.setattr(Store, "enqueue", slow_enqueue)
        uploading = pool.submit(submit, client)
        try:
            assert entered.wait(5)
            assert client.get(existing).status_code == 200
            busy = submit(client)
            assert busy.status_code == 503 and busy.headers.get("Retry-After") == "2"
            assert client.post("/v1/comparisons", json={}).status_code == 503
            assert client.delete(existing).status_code == 204
        finally:
            release.set()
        assert uploading.result().status_code == 202
        assert submit(client).status_code == 202
