"""Create private local Docker settings once. Never overwrite an existing secret."""

import os
import secrets
from pathlib import Path

base = Path(__file__).resolve().parents[1]
os.umask(0o077)
template = (base / ".env.example").read_text()
with (base / ".env").open("x") as f:
    f.write(template.replace("EVAL_API_KEY=\n", f"EVAL_API_KEY={secrets.token_urlsafe(32)}\n"))
