import pytest
from conftest import make_pdf
from fastapi.testclient import TestClient

from paper_eval.api import create_app
from paper_eval.models import Metadata
from paper_eval.worker import run_once

COMPARE = "/v1/comparisons"
ROW_ONE = "Benchmark 1.1 2.1 3.1 4.1 5.1 6.1"
ROW_TWO = "Other 12.2 10.2 8.2 6.2 4.2 2.2"
ROW_THREE = "Unrelated 99.0 10.3 8.2 6.2 4.2 2.2"


def test_only_explicit_sessions_compared(settings, store):
    metadata = Metadata(subject="economics")
    ids = [
        store.enqueue(metadata, make_pdf(text)).session_id
        for text in [ROW_ONE, ROW_TWO, ROW_THREE, ROW_ONE, "No row"]
    ]
    with TestClient(create_app(settings)) as c:

        def get(*positions):
            return c.post(COMPARE, json={"session_ids": [ids[i] for i in positions]})

        assert get(0, 1).status_code == 409
        for _ in ids:
            assert run_once(store, "review")
        assert get(0, 3).status_code == 422
        assert get(0, 0).status_code == 422
        assert get(0, 2).json()["outcome"] == "no_matches_in_scope"
        assert get(0, 4).json()["outcome"] == "insufficient_evidence"
        result = get(0, 1, 2)
        assert not any(i in result.text for i in ids)
        data = result.json()
        assert data["matched_groups"] == 1 and data["candidate_pairs"]["numeric_row"] == 3
        a, b = data["matches"][0]["occurrences"]
        assert a["document"] == 1 and b["document"] == 2
        assert b["first"]["numeric_scale"] == 2 * a["first"]["numeric_scale"]
        assert a["first"]["page"] == a["first"]["line"] == 1
        assert store.delete(ids[1])
        assert get(0, 1).status_code == 404


@pytest.mark.parametrize("body", [[], ["bad", "identifier"], ["X" * 43] * 9])
def test_comparison_validation(settings, body):
    with TestClient(create_app(settings)) as c:
        assert c.post(COMPARE, json={"session_ids": body}).status_code == 422
        assert c.post(COMPARE, content=b"{}").status_code == 415
        assert (
            c.post(
                COMPARE, headers={"content-type": "application/json"}, content=b"x" * 5000
            ).status_code
            == 413
        )
