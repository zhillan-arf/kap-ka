"""The worker owns progress. The model supplies evidence leads, never the verdict."""

from collections.abc import Callable
from datetime import UTC, datetime
from importlib.metadata import version
from time import perf_counter_ns

import httpx

from . import __version__
from .agent import review
from .checks import deterministic
from .config import Settings
from .extraction import ExtractionFailed, extract
from .models import Check, DocumentSummary, Report, Stage, Verdict
from .playbooks import load_skill
from .references import references
from .store import Job, digest


def decide(checks: list[Check]) -> tuple[Verdict, str]:
    if any(c.flagged for c in checks):
        return (
            "review_required",
            "One or more observations need independent review against the cited evidence.",
        )
    if any(
        c.status in ("incomplete", "failed") or (c.id == "subject" and c.status == "skipped")
        for c in checks
    ):
        return (
            "insufficient_evidence",
            "The available checks did not raise a flag, but review coverage is incomplete.",
        )
    return (
        "no_flags_in_scope",
        "The checks performed raised no flags. This does not verify the sources or establish reliability.",
    )


def evaluate(
    job: Job,
    settings: Settings,
    progress: Callable[[Stage | None], None],
    *,
    web: httpx.Client,
    model: httpx.Client,
) -> Report:
    stage_ms = {}
    started = perf_counter_ns()

    def advance(current: str, following: Stage):
        nonlocal started
        stage_ms[current] = (perf_counter_ns() - started) // 1_000_000
        progress(following)
        started = perf_counter_ns()

    if digest(job.pdf) != job.sha256:
        raise ExtractionFailed("integrity_error")
    skill = load_skill(job.metadata.subject)
    doc = extract(job.pdf, settings)
    advance("extracting", "checking")
    pages = [p.summary() for p in doc.pages]
    document = DocumentSummary(
        sha256=job.sha256, bytes=len(job.pdf), pages=pages, extractor=doc.extractor, ocr=doc.ocr
    )
    checks, findings, fingerprints = deterministic(doc)
    readable = sum(p.characters >= 40 for p in pages)
    partial = readable < len(pages) or any(p.source == "ocr" for p in pages) or bool(doc.warnings)
    checks.insert(
        0,
        Check(
            id="extraction",
            procedure="Extract page text, embedded images and selected vector paths.",
            status="incomplete" if partial else "no_flag",
            tested=len(pages),
            flagged=0,
            note=f"{readable}/{len(pages)} pages contain at least 40 extracted characters.",
        ),
    )
    limitations = [
        "Screening only. Editorial decisions and any conduct assessment require independent review.",
        "PDF reading order, OCR and table alignment can change numbers. Verify excerpts on the original.",
        "Image checks compare decoded sources and selected textures within them. Boxes bound matching patches, not necessarily whole panels. Inspect masks, crops, legends and disclosed reuse.",
        "Trace checks cover selected vector paths. They cannot assess raster curves or authenticate underlying measurements.",
        "No raw data, confidential records, separate supplements or cross-paper corpus were examined.",
        *doc.warnings,
    ]
    if partial:
        limitations.append(
            "Sparse, OCR-derived or partially processed pages need visual inspection."
        )
    advance("checking", "references")
    online, notices, records = references(web, settings, job.metadata, doc, lambda: progress(None))
    checks.append(online)
    findings.extend(notices)
    if online.status == "skipped":
        limitations.append("No public identifiers were sent for external checks.")
    elif online.status == "incomplete":
        limitations.append("Public record coverage is incomplete. See the lookup register.")
    advance("references", "reviewing")
    subject, leads, review_log = review(
        model, settings, skill, doc, records, lambda: progress(None), tuple(findings)
    )
    checks.append(subject)
    findings.extend(leads)
    if subject.status == "skipped":
        limitations.append(subject.note)
    else:
        limitations.append(
            "Subject review uses extracted text. An exact quote verifies location only."
        )
    if subject.status in ("failed", "incomplete"):
        limitations.append(
            "The model could not complete a grounded review of all required material."
        )
    advance("reviewing", "reporting")
    verdict, rationale = decide(checks)
    return Report(
        service_version=__version__,
        generated_at=datetime.now(UTC),
        stage_ms=stage_ms,
        tool_versions={
            package: version(package)
            for package in ("scipy", "pillow", "numpy", "opencv-python-headless")
        },
        metadata=job.metadata,
        document=document,
        skill=skill.info,
        checks=checks,
        findings=findings,
        fingerprints=fingerprints,
        public_records=records,
        review=review_log,
        limitations=limitations,
        verdict=verdict,
        rationale=rationale,
    )
