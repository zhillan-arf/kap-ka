"""Load the shared instructions and exactly one versioned subject protocol."""

import hashlib
import re
from dataclasses import dataclass
from functools import cache
from importlib.resources import files

from .models import SkillInfo, Subject


@dataclass(frozen=True)
class Skill:
    info: SkillInfo
    instructions: str


def _body(name: str) -> str:
    text = files("paper_eval").joinpath("skills", f"review-{name}", "SKILL.md").read_text("utf-8")
    _, header, body = text.split("---", 2)
    if f"name: review-{name}\n" not in header or not body.strip():
        raise ValueError("Invalid review skill")
    return body.strip()


@cache
def load_skill(subject: Subject) -> Skill:
    instructions = _body("paper") + "\n\n" + _body(subject.value)
    criteria = re.findall(r"^(\d+)\. \*\*([^*]+)\*\*", instructions, re.MULTILINE)
    if [int(i) for i, _ in criteria] != list(range(1, 10)):
        raise ValueError(f"Incomplete protocol for {subject}")
    info = SkillInfo(
        subject=subject,
        version="1.0",
        sha256=hashlib.sha256(instructions.encode()).hexdigest(),
        criteria=[label for _, label in criteria],
    )
    return Skill(info, instructions)
