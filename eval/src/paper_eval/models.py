"""Types shared across the API, worker and persisted reports."""

import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    field_validator,
    model_validator,
)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Subject(StrEnum):
    BIOLOGY = "biology"
    ECONOMICS = "economics"
    EDUCATION = "education"
    MEDICINE = "medicine"
    PHYSICS = "physics"
    PSYCHOLOGY = "psychology"
    SOCIOLOGY = "sociology"


# A conservative subset suitable for a single encoded Crossref path segment.
DOI_PATTERN = r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]{1,180}"
IDENTIFIER = re.compile(
    rf"(?<![\w.])(?:{DOI_PATTERN}|NCT\d{{8}})(?![\w/])", re.IGNORECASE | re.ASCII
)
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Metadata(Model):
    subject: Subject
    publication_status: Literal["submitted", "published"] = "submitted"
    version: Label | None = None
    title: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
        | None
    ) = None
    doi: str | None = Field(None, pattern=f"^{DOI_PATTERN}$")
    language: Literal["en", "id", "other"] | None = None
    allow_online: StrictBool = Field(
        False,
        description="Allow sending public DOI and trial IDs to Crossref and ClinicalTrials.gov. Published papers only.",
    )

    @field_validator("subject", mode="before")
    @classmethod
    def normalize_subject(cls, value):
        return value.strip().lower() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        if self.allow_online and self.publication_status != "published":
            raise ValueError("Online checks require a published paper")
        return self


class State(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


Stage = Literal[
    "queued", "extracting", "checking", "references", "reviewing", "reporting", "done", "failed"
]
Verdict = Literal["review_required", "insufficient_evidence", "no_flags_in_scope"]
ErrorCode = Literal[
    "invalid_pdf",
    "encrypted_pdf",
    "page_limit",
    "extraction_limit",
    "extractor_unavailable",
    "integrity_error",
    "worker_interrupted",
    "processing_error",
]


class Session(Model):
    session_id: str
    state: State
    stage: Stage
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    attempts: int
    verdict: Verdict | None = None
    error: ErrorCode | None = None


class SkillInfo(Model):
    subject: Subject
    version: str
    sha256: str
    criteria: list[str]


class PageSummary(Model):
    page: int
    source: Literal["native", "ocr", "unreadable"]
    characters: int
    text_sha256: str | None = None
    images: int
    traces: int


class DocumentSummary(Model):
    sha256: str
    bytes: int
    pages: list[PageSummary]
    extractor: str
    ocr: str | None


Box = tuple[float, float, float, float]


class Anchor(Model):
    page: int | None = None
    quote: str | None = None
    box: Box | None = None
    record_id: str | None = None
    locator: str | None = None


class Finding(Model):
    id: str
    check_id: str
    title: str
    observation: str
    evidence: list[Anchor] = Field(min_length=1)
    alternative: str
    next_step: str
    status: Literal["unresolved", "untestable", "substantiated"] = "unresolved"
    impact: Literal["none", "local", "central", "unknown"] = "unknown"
    # Reproducible arithmetic, transforms or evidence fingerprints, never model scores.
    details: dict[str, str | int | float | list[float]] = Field(default_factory=dict)


class Check(Model):
    id: str
    procedure: str
    status: Literal["no_flag", "flagged", "not_applicable", "skipped", "incomplete", "failed"]
    tested: int = Field(ge=0)
    flagged: int = Field(ge=0)
    skipped: int = Field(default=0, ge=0)
    note: str


class Update(Model):
    kind: str
    doi: str | None
    source: str | None
    date: str | None


class PublicRecord(Model):
    model_config = ConfigDict(validate_assignment=True)
    id: str
    identifier: str
    role: Literal["paper_metadata", "mentioned_id"]
    pages: list[int]
    source: Literal["Crossref", "ClinicalTrials.gov"]
    url: str
    accessed_at: datetime
    status: Literal["ok", "not_found", "unavailable", "invalid_response"]
    response_sha256: str | None = None
    title: str | None = None
    updates: list[Update] = Field(default_factory=list, max_length=16)
    registry: dict[str, str] = Field(default_factory=dict)
    omitted_updates: int = Field(default=0, ge=0)
    omitted_primary_outcomes: int = Field(default=0, ge=0)


class Assessment(Model):
    window: int
    criterion: int
    status: Literal["no_flag", "unresolved", "untestable", "not_applicable"]
    reason: str
    evidence: list[Anchor]


class ReviewLog(Model):
    model: str | None = None
    system_prompt_sha256: str | None = None
    windows: int = 0
    completed: int = 0
    calls: int = 0
    pages_read: list[int] = Field(default_factory=list)
    records_read: list[str] = Field(default_factory=list)
    assessments: list[Assessment] = Field(default_factory=list)
    untested_criteria: list[int] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class Fingerprint(Model):
    kind: Literal["numeric_row", "image", "trace"]
    sha256: str
    page: int
    line: int | None = None
    box: Box | None = None
    numeric_scale: int | None = None


class Report(Model):
    schema_version: Literal["1.0"] = "1.0"
    service_version: str
    generated_at: datetime
    stage_ms: dict[str, int] = Field(default_factory=dict)
    tool_versions: dict[str, str] = Field(default_factory=dict)
    metadata: Metadata
    document: DocumentSummary
    skill: SkillInfo
    checks: list[Check]
    findings: list[Finding]
    fingerprints: list[Fingerprint]
    public_records: list[PublicRecord]
    review: ReviewLog
    limitations: list[str]
    verdict: Verdict
    rationale: str
    human_review_required: Literal[True] = True
    conduct: Literal["not_assessed"] = "not_assessed"
