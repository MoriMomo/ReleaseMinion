"""Merge the analyst's result with the verifier's judgement (deterministic).

The verifier can change the outcome: a REJECTED finding drops its edits and
changelog entry, DOWNGRADED lowers severity one step, and a REJECTed edit is
dropped even when its finding stands. Anything the verifier did not judge is
kept but listed as unverified. Edits that target a file the findings did not
name, or a path outside the repo, are dropped regardless of the verifier.
"""

from __future__ import annotations

from pathlib import PurePosixPath, PureWindowsPath

from pydantic import BaseModel, Field

from .schemas import (
    AnalysisItem,
    AnalysisResult,
    ChangelogEntry,
    DocEdit,
    FindingAssessment,
    VerifierReport,
)

_LOWER = {"high": "medium", "medium": "low", "low": "low"}


class MergedResult(BaseModel):
    items: list[AnalysisItem] = Field(default_factory=list)
    assessments: list[FindingAssessment] = Field(default_factory=list)
    accepted_edits: list[DocEdit] = Field(default_factory=list)
    dropped: dict[str, str] = Field(default_factory=dict)
    changelog: list[ChangelogEntry] = Field(default_factory=list)
    unverified: list[str] = Field(default_factory=list)


def is_unsafe_path(path: str) -> bool:
    if not path or PurePosixPath(path).is_absolute() or PureWindowsPath(path).is_absolute():
        return True
    if PureWindowsPath(path).drive or path.startswith(("/", "\\")):
        return True
    return ".." in PureWindowsPath(path).parts


def _allowed_targets(item: AnalysisItem) -> set[str]:
    targets = {hit.path for hit in item.hits}
    if item.candidate_doc:
        targets.add(item.candidate_doc)
    return targets


def merge(
    items: list[AnalysisItem],
    analysis: AnalysisResult,
    verifier: VerifierReport | None,
) -> MergedResult:
    by_id = {item.finding_id: item for item in items}
    finding_verdicts = {
        v.finding_id: v for v in (verifier.findings if verifier else []) if v.finding_id in by_id
    }
    edit_ids = {e.edit_id for e in analysis.edits}
    edit_verdicts = {
        v.edit_id: v for v in (verifier.edits if verifier else []) if v.edit_id in edit_ids
    }

    result = MergedResult(items=items)
    rejected_findings: set[str] = set()
    for finding_id in by_id:
        verdict = finding_verdicts.get(finding_id)
        if verdict is None:
            result.unverified.append(finding_id)
        elif verdict.verdict == "REJECTED":
            rejected_findings.add(finding_id)
            result.dropped[finding_id] = f"verifier: {verdict.reason}"

    for assessment in analysis.assessments:
        if assessment.finding_id not in by_id or assessment.finding_id in rejected_findings:
            continue
        verdict = finding_verdicts.get(assessment.finding_id)
        if verdict is not None and verdict.verdict == "DOWNGRADED":
            assessment = assessment.model_copy(
                update={"severity": _LOWER[assessment.severity]}
            )
        result.assessments.append(assessment)

    for edit in analysis.edits:
        item = by_id.get(edit.finding_id)
        verdict = edit_verdicts.get(edit.edit_id)
        if is_unsafe_path(edit.target_file):
            result.dropped[edit.edit_id] = "unsafe path"
        elif item is None:
            result.dropped[edit.edit_id] = "unknown finding"
        elif edit.finding_id in rejected_findings:
            result.dropped[edit.edit_id] = "finding rejected"
        elif edit.target_file not in _allowed_targets(item):
            result.dropped[edit.edit_id] = "target not in findings"
        elif verdict is not None and verdict.verdict == "REJECT":
            result.dropped[edit.edit_id] = f"verifier: {verdict.reason}"
        else:
            if verdict is None:
                result.unverified.append(edit.edit_id)
            result.accepted_edits.append(edit)

    result.changelog = [
        entry
        for entry in analysis.changelog
        if entry.finding_id in by_id and entry.finding_id not in rejected_findings
    ]
    return result
