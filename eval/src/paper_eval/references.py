"""Look up published identifiers only. No PDF or model-supplied URLs are followed."""

import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from . import __version__
from .checks import Screen
from .config import MIB, Settings
from .extraction import Extraction
from .models import DOI_PATTERN, IDENTIFIER, Anchor, Check, Finding, Metadata, PublicRecord, Update
from .net import request_bytes
from .store import digest

AGENT = f"kap-ka-eval/{__version__} (scholarly metadata checks)"
CROSSREF = "https://api.crossref.org/works/"
TRIALS = "https://clinicaltrials.gov/api/v2/studies/"
NOTICES = {
    "retraction",
    "expression_of_concern",
    "expression-of-concern",
    "expression of concern",
    "withdrawal",
}


def identifiers(metadata: Metadata, doc: Extraction) -> dict[str, list[int]]:
    ids: dict[str, list[int]] = {}
    if metadata.doi:
        ids[metadata.doi.lower()] = []
    for page in doc.pages:
        for match in IDENTIFIER.finditer(page.text):
            value = match.group().rstrip(".;:")
            while value.endswith(")") and value.count("(") < value.count(")"):
                value = value[:-1]
            if value.upper().startswith("NCT"):
                value = value.upper()
            elif re.fullmatch(DOI_PATTERN, value, re.ASCII):
                value = value.lower()
            else:
                continue
            pages = ids.setdefault(value, [])
            if not pages or pages[-1] != page.number:
                pages.append(page.number)
    return ids


def short(value, limit=350) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Expected string metadata")
    text = " ".join(value.split())[:limit]
    text.encode("utf-8")  # Reject lone surrogates before storing the record.
    return text


def required(value, limit=350) -> str:
    text = short(value, limit)
    if not text:
        raise ValueError("Missing record field")
    return text


def crossref(record: PublicRecord, data):
    work = data["message"]
    if work["DOI"].lower() != record.identifier.lower():
        raise ValueError("Different work returned")
    titles = work.get("title", [])
    if not isinstance(titles, list):
        raise ValueError("Invalid title")
    record.title = short(titles[0]) if titles else None
    # An update-to field on a notice describes another article. Never reverse the edge.
    updates = work.get("updated-by", [])
    if not isinstance(updates, list):
        raise ValueError("Invalid update list")
    # Retain retraction/concern links even if the work has many unrelated updates.
    notices: list[Update] = []
    other: list[Update] = []
    for update in updates:
        kind = required(update["type"], 80).lower()
        bucket = notices if kind in NOTICES else other
        if len(bucket) < 16:
            bucket.append(
                Update(
                    kind=kind,
                    doi=short(update.get("DOI"), 200),
                    source=short(update.get("source"), 80),
                    date=short(update.get("updated", {}).get("date-time"), 40),
                )
            )
    record.updates = (notices + other)[:16]
    record.omitted_updates = len(updates) - len(record.updates)


def clinical_trials(record: PublicRecord, data):
    protocol = data["protocolSection"]
    identity = protocol["identificationModule"]
    if identity["nctId"] != record.identifier:
        raise ValueError("Different study returned")
    record.title = short(identity.get("briefTitle"))
    status = protocol.get("statusModule", {})
    registry = {}
    for field in ("startDateStruct", "studyFirstPostDateStruct", "lastUpdatePostDateStruct"):
        if date := status.get(field, {}).get("date"):
            registry[field] = required(date, 32)
    outcomes = protocol.get("outcomesModule", {}).get("primaryOutcomes", [])
    if not isinstance(outcomes, list):
        raise ValueError("Invalid outcomes list")
    for i, outcome in enumerate(outcomes[:5], 1):
        registry[f"primary_outcome_{i}"] = required(outcome["measure"])
        if frame := outcome.get("timeFrame"):
            registry[f"time_frame_{i}"] = required(frame, 150)
    record.registry = registry
    record.omitted_primary_outcomes = max(0, len(outcomes) - 5)


def lookup(client: httpx.Client, record: PublicRecord) -> bool:
    """Return whether further requests to this source should pause."""
    try:
        raw = request_bytes(
            client, "GET", record.url, limit=2 * MIB, timeout=7, headers={"User-Agent": AGENT}
        )
        record.response_sha256 = digest(raw)
        data = json.loads(raw)
        if record.source == "Crossref":
            crossref(record, data)
        else:
            clinical_trials(record, data)
        record.status = "ok"
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            record.status = "not_found"
        return exc.response.status_code in (403, 429) or exc.response.status_code >= 500
    except httpx.HTTPError:
        return True
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
        record.status = "invalid_response"
        record.title = None
        record.updates.clear()
        record.registry.clear()
    return False


def references(
    client: httpx.Client,
    settings: Settings,
    metadata: Metadata,
    doc: Extraction,
    checkpoint: Callable[[], None],
) -> tuple[Check, list[Finding], list[PublicRecord]]:
    screen = Screen(
        "references",
        "Resolve distinct DOIs in Crossref and NCT IDs in ClinicalTrials.gov. Follow incoming retractions and expressions of concern.",
    )
    ids = identifiers(metadata, doc)
    if not (
        metadata.publication_status == "published"
        and metadata.allow_online
        and settings.web_enabled
    ):
        summary = screen.summary(
            f"Online checks disabled by policy. {len(ids)} identifiers detected locally."
        )
        summary.status = "skipped"
        summary.skipped = len(ids)
        return summary, [], []
    records: list[PublicRecord] = []
    stopped = set()
    # Prioritize explicit article DOI and registry identifiers over a long bibliography.
    order = sorted(
        ids,
        key=lambda k: 0 if k == (metadata.doi or "").lower() else 1 if k.startswith("NCT") else 2,
    )
    for identifier in order:
        is_trial = identifier.startswith("NCT")
        source = "ClinicalTrials.gov" if is_trial else "Crossref"
        if len(records) >= settings.max_lookups:
            break
        if source in stopped:
            continue
        if records:
            time.sleep(0.25)
        checkpoint()
        record = PublicRecord(
            id=f"R{len(records) + 1:02}",
            identifier=identifier,
            pages=ids[identifier],
            role="paper_metadata" if identifier == (metadata.doi or "").lower() else "mentioned_id",
            source=source,
            url=(TRIALS if is_trial else CROSSREF) + quote(identifier, safe=""),
            accessed_at=datetime.now(UTC),
            status="unavailable",
        )
        if lookup(client, record):
            stopped.add(source)
        records.append(record)
        if record.status != "ok":
            continue
        screen.tested += 1
        notices = sorted({u.kind for u in record.updates if u.kind in NOTICES})
        if notices:
            label = (
                "Submitted DOI metadata"
                if record.role == "paper_metadata"
                else "DOI mentioned in text"
            )
            screen.flag(
                "Verify a linked publication notice",
                f"{label} ({identifier}) has a Crossref update of type {', '.join(notices)}.",
                [
                    Anchor(
                        record_id=record.id,
                        page=record.pages[0] if record.pages else None,
                        locator="updated-by",
                    )
                ],
                "The article may discuss the notice, use a corrected result or predate the update.",
                "Read the publisher notice and check whether a claim relies on the affected evidence.",
                identifier=identifier,
            )
    screen.skipped = len(ids) - screen.tested
    note = (
        f"{screen.tested} of {len(ids)} distinct identifiers resolved. {len(records)} requests. "
        "An absent notice cannot establish reliability. Trial records are current snapshots."
    )
    limited = sum(bool(r.omitted_updates or r.omitted_primary_outcomes) for r in records)
    if limited:
        note += f" Content limits applied to {limited} records. See omission counts."
    return (
        screen.summary(note, incomplete=bool(screen.skipped or limited)),
        screen.findings,
        records,
    )
