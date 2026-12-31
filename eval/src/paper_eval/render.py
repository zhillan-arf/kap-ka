"""Confidential Markdown projection. Untrusted strings are displayed as inert text."""

import html
import re

from .models import Anchor, PageSummary, Report


def _text(value: str) -> str:
    value = " ".join(value.split())
    return re.sub(r"([\\`*_{}\[\]()#|!~])", r"\\\1", html.escape(value, quote=False))


def _location(ref: Anchor) -> str:
    parts = []
    if ref.page:
        parts.append(f"PDF p. {ref.page}")
    if ref.box:
        parts.append("box " + ", ".join(f"{v:.2f}" for v in ref.box))
    if ref.record_id:
        parts.append(ref.record_id)
    if ref.locator:
        parts.append(_text(ref.locator))
    if ref.quote:
        parts.append("“" + _text(ref.quote) + "”")
    return " · ".join(parts)


def _coverage(pages: list[PageSummary]) -> list[str]:
    notes = []
    for label, numbers in [
        ("OCR used on PDF pages", [p.page for p in pages if p.source == "ocr"]),
        ("No readable text on PDF pages", [p.page for p in pages if p.source == "unreadable"]),
        ("Fewer than 40 characters on PDF pages", [p.page for p in pages if 0 < p.characters < 40]),
    ]:
        if numbers:
            notes.append(f"- {label} " + ", ".join(map(str, numbers)))
    return notes


def markdown(report: Report) -> str:
    meta = report.metadata
    doc = report.document
    lines = [
        "# Confidential paper screen",
        "",
        f"**{report.verdict.replace('_', ' ').capitalize()}**  ",
        report.rationale,
        "",
        "A human editor must review the evidence. Individual conduct was outside this screen.",
        "",
        f"## {_text(meta.title or 'Untitled submission')}",
        "",
        f"- {meta.subject.value.title()} · {meta.publication_status} · {_text(meta.version or 'version unspecified')}",
        f"- DOI {_text(meta.doi or 'unspecified')}",
        f"- {len(doc.pages)} pages · {doc.bytes} bytes · SHA-256 `{doc.sha256}`",
        f"- Generated {report.generated_at.isoformat()} · service {report.service_version}",
        f"- Protocol {report.skill.version} · SHA-256 `{report.skill.sha256}`",
        f"- Text extraction by {_text(doc.extractor)} · OCR {_text(doc.ocr or 'unused')}",
        *_coverage(doc.pages),
        f"- Model {_text(report.review.model or 'unconfigured')} · {report.review.completed}/{report.review.windows} text windows reviewed",
        "",
        "## Findings",
        "",
    ]
    if not report.findings:
        lines.extend(["No candidates were recorded within the checks performed.", ""])
    for f in report.findings:
        lines.extend(
            [
                f"### {f.id} · {_text(f.title)}",
                "",
                f"Observation {f.status} · Estimated impact {f.impact}",
                "",
                _text(f.observation),
                "",
            ]
        )
        lines.extend("- " + _location(e) for e in f.evidence)
        lines.extend(
            [
                "",
                "**Possible explanation**  ",
                _text(f.alternative),
                "",
                "**Independent check**  ",
                _text(f.next_step),
                "",
            ]
        )
    lines.extend(
        [
            "## Test register",
            "",
            "| Test | Status | Tested | Skipped | Flags | Method and coverage |",
            "|---|---|---:|---:|---:|---|",
        ]
    )
    for c in report.checks:
        lines.append(
            f"| {_text(c.id)} | {c.status} | {c.tested} | {c.skipped} | {c.flagged} | {_text(c.procedure)} {_text(c.note)} |"
        )
    lines.extend(["", "## Subject review", ""])
    if not report.review.assessments:
        lines.extend(
            [
                "No validated subject assessment is available. Review the first two criteria and select the others by study design.",
                "",
            ]
        )
        lines.extend(f"{i}. {_text(label)}" for i, label in enumerate(report.skill.criteria, 1))
    else:
        if report.review.untested_criteria:
            pending = [report.skill.criteria[i - 1] for i in report.review.untested_criteria]
            lines.extend(["**Still untested**  ", _text(", ".join(pending)), ""])
        for row in report.review.assessments:
            label = report.skill.criteria[row.criterion - 1]
            lines.extend(
                [f"- Window {row.window} · {_text(label)} · {row.status} · {_text(row.reason)}"]
            )
            lines.extend("  - " + _location(e) for e in row.evidence)
    if report.public_records:
        lines.extend(["", "## Public records", ""])
        for r in report.public_records:
            lines.append(
                f"- {r.id} · {r.source} · {_text(r.identifier)} · {r.role} · {r.status} · {r.accessed_at.isoformat()}"
            )
            if r.title:
                lines.append("  - " + _text(r.title))
            for u in r.updates:
                lines.append(
                    f"  - {_text(u.kind)} · {_text(u.doi or 'no notice identifier')} · {_text(u.source or 'unknown source')}"
                )
            for label, value in r.registry.items():
                lines.append(f"  - {_text(label.replace('_', ' '))} · {_text(value)}")
            if r.omitted_updates or r.omitted_primary_outcomes:
                lines.append(
                    f"  - Updates omitted {r.omitted_updates} · Primary outcomes omitted {r.omitted_primary_outcomes}"
                )
    lines.extend(["", "## Limits and next steps", ""])
    lines.extend("- " + _text(note) for note in report.limitations + report.review.errors)
    lines.extend(
        [
            "",
            "Consult the JSON report for machine-readable inputs, source digests and full lookup details.",
            "",
        ]
    )
    return "\n".join(lines)
