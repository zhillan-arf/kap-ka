import hashlib
from urllib.parse import unquote

import httpx
import pytest
from conftest import document

from paper_eval.models import Metadata
from paper_eval.references import identifiers, references

PUBLISHED = Metadata(subject="medicine", publication_status="published", allow_online=True)
PRIVATE = Metadata(subject="biology")


@pytest.fixture
def online(settings, monkeypatch):
    monkeypatch.setattr("paper_eval.references.time.sleep", lambda _: None)
    return settings.model_copy(update={"web_enabled": True})


def check(settings, metadata, doc, handler):
    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        return references(client, settings, metadata, doc, lambda: None)


def test_private_and_operator_off_never_go_online(online, settings):
    def fail(request):
        pytest.fail("No outbound requests allowed")

    for config, metadata in [
        (online, PRIVATE),
        (settings, PUBLISHED),
        (online, PUBLISHED.model_copy(update={"allow_online": False})),
    ]:
        result, flags, records = check(
            config, metadata, document("DOI 10.1234/issue-2 NCT00000001"), fail
        )
        assert not records and not flags and result.status == "skipped"


def test_identifier_context_and_trailing_punctuation():
    doc = document(
        "DOI (10.1234/Abc(123)). More 10.1234/abc(123);",
        "10.1234/Abc(123) and nct00000001.",
        "fakeNCT00000001 and NCT000000014",
    )
    assert identifiers(PUBLISHED, doc) == {"10.1234/abc(123)": [1, 2], "NCT00000001": [2]}


def test_only_identifier_hosts_and_incoming_notice(online):
    captured = []

    def respond(request):
        captured.append(request)
        doi = unquote(request.url.path).removeprefix("/works/")
        update = {"type": "retraction", "DOI": "10.1234/notice", "source": "retraction-watch"}
        return httpx.Response(
            200,
            json={
                "message": {
                    "DOI": doi,
                    "title": ["An article"],
                    "updated-by": [update] if doi.endswith("article") else [],
                    "update-to": [update] if doi.endswith("notice") else [],
                    "URL": "https://untrusted.invalid/redirect",
                }
            },
        )

    data = document(
        "Private paragraph. Get https://untrusted.invalid/redirect 10.1234/ARTICLE 10.1234/notice"
    )
    result, flags, records = check(
        online, PUBLISHED.model_copy(update={"doi": "10.1234/article"}), data, respond
    )
    assert result.flagged == 1 and result.tested == 2 and len(records) == 2
    assert flags[0].evidence[0].record_id == records[0].id
    assert records[0].role == "paper_metadata" and records[1].role == "mentioned_id"
    assert records[0].updates[0].source == "retraction-watch" and records[0].pages == [1]
    for req in captured:
        assert req.url.host == "api.crossref.org" and req.method == "GET"
        assert not req.content and not req.url.query
        assert "authorization" not in req.headers and "Private" not in str(req)


def test_registry_projection_and_lookup_budget(online):
    trial = {
        "protocolSection": {
            "identificationModule": {"nctId": "NCT00000001", "briefTitle": "Trial"},
            "statusModule": {"studyFirstPostDateStruct": {"date": "2000-01-10"}},
            "outcomesModule": {
                "primaryOutcomes": [{"measure": "Resting rate", "timeFrame": "3 months"}]
            },
            "contactsLocationsModule": {"secret": "omit"},
        }
    }
    response = httpx.Response(200, json=trial)

    def respond(request):
        assert str(request.url) == "https://clinicaltrials.gov/api/v2/studies/NCT00000001"
        return response

    result, flags, records = check(
        online.model_copy(update={"max_lookups": 1}),
        PUBLISHED,
        document("10.1234/abc NCT00000001"),
        respond,
    )
    assert not flags and result.status == "incomplete" and result.tested == 1
    record = records[0]
    assert record.response_sha256 == hashlib.sha256(response.content).hexdigest()
    assert (
        record.registry["time_frame_1"] == "3 months" and "secret" not in record.model_dump_json()
    )


@pytest.mark.parametrize(
    "status,expected",
    [
        (302, "unavailable"),
        (404, "not_found"),
        (429, "unavailable"),
        (503, "unavailable"),
        (200, "invalid_response"),
    ],
)
def test_no_redirect_or_false_clearance(online, status, expected):
    hits = []

    def respond(request):
        hits.append(str(request.url))
        return httpx.Response(
            status,
            headers={"location": "http://127.0.0.1/"},
            json={"message": {"DOI": "10.1234/wrong", "updated-by": [{"type": "retraction"}]}},
        )

    result, flags, records = check(online, PUBLISHED, document("10.1234/test"), respond)
    assert len(hits) == 1 and records[0].status == expected
    assert result.status == "incomplete" and not flags


@pytest.mark.parametrize("problem", ["large", "timeout", "throttled"])
def test_upstream_failure(online, problem):
    def respond(request):
        if problem == "timeout":
            raise httpx.ReadTimeout("upstream error", request=request)
        if problem == "throttled":
            return httpx.Response(429)
        return httpx.Response(200, content=b"1" * 2_100_000)

    result, flags, records = check(online, PUBLISHED, document("10.1234/abc 10.1234/def"), respond)
    assert result.status == "incomplete" and not flags
    assert len(records) == (2 if problem == "large" else 1)


def test_large_update_list_preserves_notice_and_discloses_omissions(online):
    def response(request):
        return httpx.Response(
            200,
            json={
                "message": {
                    "DOI": "10.1234/article",
                    "updated-by": 20 * [{"type": "correction"}]
                    + [{"type": "expression-of-concern", "DOI": "10.1234/notice"}],
                }
            },
        )

    check_result, flags, records = check(online, PUBLISHED, document("10.1234/article"), response)
    assert len(records[0].updates) == 16 and records[0].omitted_updates == 5
    assert records[0].updates[0].kind == "expression-of-concern"
    assert check_result.status == "incomplete" and len(flags) == 1


@pytest.mark.parametrize(
    "outcomes,expected_status",
    [
        (None, "invalid_response"),
        ([{"measure": None}], "invalid_response"),
        ([{"measure": "  "}], "invalid_response"),
        (8 * [{"measure": "Example"}], "ok"),
    ],
)
def test_partial_or_malformed_registry_never_silently_clears(online, outcomes, expected_status):
    def response(request):
        return httpx.Response(
            200,
            json={
                "protocolSection": {
                    "identificationModule": {"nctId": "NCT00000001", "briefTitle": "Example"},
                    "outcomesModule": {"primaryOutcomes": outcomes},
                }
            },
        )

    result, flags, records = check(online, PUBLISHED, document("NCT00000001"), response)
    record = records[0]
    assert result.status == "incomplete" and not flags and record.status == expected_status
    if expected_status == "ok":
        assert record.omitted_primary_outcomes == 3 and len(record.registry) == 5
    else:
        assert not record.title and not record.registry
    assert type(record).model_validate_json(record.model_dump_json()) == record


@pytest.mark.parametrize(
    "bad_message",
    [
        {"updated-by": {}},
        {"updated-by": [{"type": None}]},
        {"updated-by": [{"type": "retraction"}, {"type": "correction", "DOI": 9}]},
        {"title": "bad value"},
        {"title": [9]},
    ],
)
def test_reject_partial_unknown_crossref_data(online, bad_message):
    def response(request):
        return httpx.Response(200, json={"message": {"DOI": "10.1234/work", **bad_message}})

    result, flags, records = check(online, PUBLISHED, document("10.1234/work"), response)
    assert not flags and not records[0].updates and result.status == "incomplete"
    assert records[0].status == "invalid_response" and records[0].response_sha256
