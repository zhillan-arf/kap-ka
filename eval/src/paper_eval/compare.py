"""Private, on-demand joins of explicit sessions. No global corpus, no directory of IDs."""

from collections import Counter, defaultdict
from typing import Annotated, Literal

from pydantic import Field

from .models import Fingerprint, Model, Report

MAX_GROUPS = 100


class CompareRequest(Model):
    session_ids: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$")]] = Field(
        min_length=2, max_length=8
    )


class ComparedDocument(Model):
    number: int
    sha256: str
    counts: dict[str, int]


class Occurrence(Model):
    document: int
    count: int
    first: Fingerprint


class Match(Model):
    kind: str
    occurrences: list[Occurrence]


class Comparison(Model):
    documents: list[ComparedDocument]
    candidate_pairs: dict[str, int]
    matched_groups: int
    matches: list[Match]
    outcome: Literal["review_required", "no_matches_in_scope", "insufficient_evidence"]
    limitations: list[str]


def compare(reports: list[Report]) -> Comparison:
    if len({r.document.sha256 for r in reports}) != len(reports):
        raise ValueError(
            "Supply distinct PDFs. Identical files cannot support an independent comparison."
        )
    documents = []
    index: dict[tuple[str, str], dict[int, list[Fingerprint]]] = defaultdict(
        lambda: defaultdict(list)
    )
    previous: Counter[str] = Counter()
    pairs = {"numeric_row": 0, "image": 0, "trace": 0}
    for i, report in enumerate(reports, 1):
        counts = Counter(f.kind for f in report.fingerprints)
        for kind, count in counts.items():
            pairs[kind] += count * previous[kind]
        previous.update(counts)
        documents.append(ComparedDocument(number=i, sha256=report.document.sha256, counts=counts))
        for f in report.fingerprints:
            index[(f.kind, f.sha256)][i].append(f)
    matches: list[Match] = []
    total = 0
    for (feature_kind, _), papers in index.items():
        if len(papers) < 2:
            continue
        total += 1
        if len(matches) < MAX_GROUPS:
            occurrences = [
                Occurrence(document=i, count=len(group), first=group[0])
                for i, group in papers.items()
            ]
            matches.append(Match(kind=feature_kind, occurrences=occurrences))
    notes = [
        "Document numbers follow the request order. Counts cover cross-document pairs of the same kind.",
        "Only indexed objects are compared. Check each report for extraction limits. No match cannot rule out reuse.",
        "Compare claims, captions, shared controls, translations, earlier versions and licensing. Matches alone cannot establish wrongdoing.",
    ]
    if total > len(matches):
        notes.append(f"Showing the first {MAX_GROUPS} matching groups.")
    return Comparison(
        documents=documents,
        candidate_pairs=pairs,
        matched_groups=total,
        matches=matches,
        limitations=notes,
        outcome="review_required"
        if total
        else "no_matches_in_scope"
        if any(pairs.values())
        else "insufficient_evidence",
    )
