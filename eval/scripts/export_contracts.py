"""Regenerate the checked-in contracts from the runtime validators."""

import json
import secrets
from pathlib import Path

from pydantic import SecretStr

from paper_eval.agent import REPLY
from paper_eval.api import create_app
from paper_eval.config import Settings
from paper_eval.gateway import openapi

# Export the default protected deployment, without using a live key or a database.
protected = Settings(api_key=SecretStr(secrets.token_urlsafe(32)), llm_url=None, llm_model=None)
for filename, schema in [
    ("api.openapi.json", create_app(protected).openapi()),
    ("llm.openapi.json", openapi()),
    ("agent-reply.schema.json", REPLY.json_schema()),
]:
    dest = Path(__file__).resolve().parents[1] / "docs" / filename
    dest.write_text(json.dumps(schema, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
