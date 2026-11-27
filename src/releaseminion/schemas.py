"""Typed contracts between the deterministic stages and the model.

``AnalysisItem`` is what the model sees (bounded, structured, no raw diffs).
``AnalysisResult`` and ``VerifierReport`` are what the model must return; they
are passed to ``Agent(output_type=...)`` so replies are schema-validated.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .crosscheck import DocFinding, DocHit
from .delta import DriftReport


class AnalysisItem(BaseModel):
    """One drift finding, with its doc locations when the cross-check found any."""

    finding_id: str
    surface: str
    change: str
    symbol: str
    kind: str | None = None  # "stale_doc_ref" | "undocumented_surface" | None
    hits: list[DocHit] = Field(default_factory=list)
    candidate_doc: str | None = None
    evidence: list[str] = Field(default_factory=list)  # prefetched, bounded


def build_items(
    report: DriftReport, doc_findings: list[DocFinding]
) -> list[AnalysisItem]:
    """Stable ``F01``.. ids in report order, doc findings merged by (surface, symbol)."""
    by_key = {(d.surface, d.symbol): d for d in doc_findings}
    items: list[AnalysisItem] = []
    for index, finding in enumerate(report.findings, start=1):
        doc = by_key.get((finding.surface, finding.symbol))
        items.append(
            AnalysisItem(
                finding_id=f"F{index:02d}",
                surface=finding.surface,
                change=finding.change,
                symbol=finding.symbol,
                kind=doc.kind if doc else None,
                hits=list(doc.hits) if doc else [],
                candidate_doc=doc.candidate_doc if doc else None,
            )
        )
    return items


class DocEdit(BaseModel):
    edit_id: str
    finding_id: str
    target_file: str
    old_text: str = Field(description="Exact text currently in target_file (must occur once).")
    new_text: str
    rationale: str


class ChangelogEntry(BaseModel):
    finding_id: str
    text: str


class FindingAssessment(BaseModel):
    finding_id: str
    user_facing: bool
    severity: Literal["high", "medium", "low"]
    note: str


class AnalysisResult(BaseModel):
    assessments: list[FindingAssessment] = Field(default_factory=list)
    edits: list[DocEdit] = Field(default_factory=list)
    changelog: list[ChangelogEntry] = Field(default_factory=list)


class FindingVerdict(BaseModel):
    finding_id: str
    verdict: Literal["CONFIRMED", "DOWNGRADED", "REJECTED"]
    reason: str


class EditVerdict(BaseModel):
    edit_id: str
    verdict: Literal["ACCEPT", "REJECT"]
    reason: str


class VerifierReport(BaseModel):
    findings: list[FindingVerdict] = Field(default_factory=list)
    edits: list[EditVerdict] = Field(default_factory=list)
