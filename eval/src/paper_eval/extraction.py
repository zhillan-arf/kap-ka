"""Data-only boundary between an untrusted PDF parser and the queue worker."""

import hashlib
import os
import subprocess
import sys
from typing import Literal

import httpx
from pydantic import Field, ValidationError, model_validator

from .config import MIB, Settings
from .models import Box, ErrorCode, Model, PageSummary

MAX_CHARS = 400_000
MAX_FEATURES = 800
MAX_RESULT_BYTES = 8 * MIB

ERRORS: dict[int, ErrorCode] = {
    2: "invalid_pdf",
    3: "encrypted_pdf",
    4: "page_limit",
    5: "extraction_limit",
}


class ExtractionFailed(Exception):
    def __init__(self, code: ErrorCode):
        self.code = code
        super().__init__(code)


class RegionMatch(Model):
    boxes: tuple[Box, Box]
    clockwise_turns: int = Field(ge=0, le=3)
    translation: tuple[int, int]
    patches: int = Field(ge=5, le=1500)
    min_correlation: float = Field(ge=0.97, le=1)


class RegionScan(Model):
    reduction: int = Field(ge=1, le=8)
    keypoints: int = Field(ge=0, le=1500)
    candidate_pairs: int = Field(ge=0, le=750)
    match: RegionMatch | None = None


class Feature(Model):
    kind: Literal["image", "trace"]
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    box: Box
    points: int = 0
    regions: RegionScan | None = None

    @model_validator(mode="after")
    def check_geometry(self):
        left, bottom, right, top = self.box
        if self.kind == "trace":
            if self.regions or not 12 <= self.points <= 4096 or right <= left or top <= bottom:
                raise ValueError("Invalid trace geometry")
        elif self.points:
            raise ValueError("An image has no trace points")
        return self


class Page(Model):
    number: int = Field(ge=1)
    text: str = Field(max_length=MAX_CHARS)
    source: Literal["native", "ocr", "unreadable"]
    features: list[Feature] = Field(default_factory=list, max_length=MAX_FEATURES)

    def summary(self) -> PageSummary:
        return PageSummary(
            page=self.number,
            source=self.source,
            characters=len(self.text),
            text_sha256=hashlib.sha256(self.text.encode()).hexdigest(),
            images=sum(f.kind == "image" for f in self.features),
            traces=sum(f.kind == "trace" for f in self.features),
        )


class Extraction(Model):
    pages: list[Page] = Field(min_length=1, max_length=300)
    extractor: str = Field(max_length=120)
    ocr: str | None = Field(None, max_length=120)
    warnings: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def check_limits(self):
        if any(i != p.number for i, p in enumerate(self.pages, 1)):
            raise ValueError("Invalid page order")
        if any(len(warning) > 300 for warning in self.warnings):
            raise ValueError("Invalid extractor warning")
        if (
            sum(len(p.text) for p in self.pages) > MAX_CHARS
            or sum(len(p.features) for p in self.pages) > MAX_FEATURES
        ):
            raise ValueError("Extraction too large")
        return self


def check_envelope(data: bytes, settings: Settings):
    if len(data) > settings.max_bytes:
        raise ExtractionFailed("extraction_limit")
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-4096:]:
        raise ExtractionFailed("invalid_pdf")


def run_child(data: bytes, settings: Settings) -> Extraction:
    """Only the child imports PDFium. No user filenames, inherited secrets or shell."""
    check_envelope(data, settings)
    command = [
        sys.executable,
        "-I",
        "-m",
        "paper_eval.pdf_child",
        str(settings.max_pages),
        str(settings.ocr_pages),
        settings.ocr_languages,
    ]
    try:
        proc = subprocess.run(
            command,
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=settings.extraction_timeout,
            check=False,
            env={
                "PATH": os.defpath,
                "OMP_THREAD_LIMIT": "1",
                "OPENBLAS_NUM_THREADS": "1",
                "LANG": "C.UTF-8",
            },
        )
        if proc.returncode:
            raise ExtractionFailed(ERRORS.get(proc.returncode, "extraction_limit"))
        return Extraction.model_validate_json(proc.stdout)
    except (subprocess.TimeoutExpired, ValidationError) as exc:
        raise ExtractionFailed("extraction_limit") from exc


def extract(data: bytes, settings: Settings) -> Extraction:
    if not settings.extractor_url:
        return run_child(data, settings)
    check_envelope(data, settings)
    try:
        with (
            httpx.Client(timeout=settings.extraction_timeout + 10, trust_env=False) as client,
            client.stream(
                "POST",
                str(settings.extractor_url),
                content=data,
                headers={"Content-Type": "application/pdf", "Accept-Encoding": "identity"},
                follow_redirects=False,
            ) as response,
        ):
            if response.status_code == 422:
                code = response.headers.get("X-Extraction-Error")
                if code in ERRORS.values():
                    raise ExtractionFailed(code)
            response.raise_for_status()
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise ExtractionFailed("extractor_unavailable")
            result = bytearray()
            for chunk in response.iter_bytes():
                if len(result) + len(chunk) > MAX_RESULT_BYTES:
                    raise ExtractionFailed("extraction_limit")
                result.extend(chunk)
        extraction = Extraction.model_validate_json(result)
        if len(extraction.pages) > settings.max_pages:
            raise ExtractionFailed("page_limit")
        return extraction
    except (httpx.HTTPError, ValidationError) as exc:
        raise ExtractionFailed("extractor_unavailable") from exc
