"""Deployment policy. Request fields cannot set hosts, secrets or resource limits."""

from pathlib import Path
from typing import Self

from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIB = 1024 * 1024


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="EVAL_", env_ignore_empty=True, extra="ignore", hide_input_in_errors=True
    )

    database: Path = Path("data/sessions.db")
    api_key: SecretStr | None = None
    max_pdf_mb: int = Field(20, ge=1, le=64)
    max_pages: int = Field(80, ge=1, le=300)
    max_stored_mb: int = Field(2048, ge=1)
    max_pending: int = Field(50, ge=1)
    retention_hours: int = Field(168, ge=1)
    poll_seconds: float = Field(1, ge=0.05, le=10)
    lease_seconds: int = Field(90, ge=15)
    max_attempts: int = Field(3, ge=1, le=10)

    extractor_url: AnyHttpUrl | None = None
    extraction_timeout: int = Field(120, ge=5, le=600)
    ocr_pages: int = Field(8, ge=0, le=50)
    ocr_languages: str = Field("eng", pattern=r"^[a-z]{3}(\+[a-z]{3}){0,3}$")

    web_enabled: bool = False
    max_lookups: int = Field(10, ge=1, le=25)

    # Full endpoint. No implicit cloud fallback, discovery, or server startup.
    llm_url: AnyHttpUrl | None = None
    llm_model: str | None = Field(None, min_length=1, max_length=128)
    llm_key: SecretStr | None = None
    llm_timeout: float = Field(90, ge=1, le=600)
    llm_max_windows: int = Field(6, ge=1, le=30)

    @property
    def max_bytes(self) -> int:
        return self.max_pdf_mb * MIB

    @model_validator(mode="after")
    def validate_deployment(self) -> Self:
        if bool(self.llm_url) != bool(self.llm_model):
            raise ValueError("Set EVAL_LLM_URL and EVAL_LLM_MODEL together")
        for url in (self.llm_url, self.extractor_url):
            if url and (url.username or url.password or url.fragment or url.query):
                raise ValueError("Use an endpoint without credentials, query or fragment")
        if self.api_key and len(self.api_key.get_secret_value()) < 24:
            raise ValueError("EVAL_API_KEY must be at least 24 characters")
        return self
