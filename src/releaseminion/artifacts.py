"""Per-run artifact folder: machine-readable JSON plus human-readable Markdown.

``bundle.json`` is the source of truth that ``apply`` reloads; the other files
are views of it for people (and for the demo).
"""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .delta import DriftReport
from .merge import MergedResult
from .schemas import AnalysisItem, AnalysisResult, VerifierReport


class RunBundle(BaseModel):
    run_id: str
    repo: str
    base_ref: str
    head_ref: str
    head_commit: str
    drift: DriftReport
    items: list[AnalysisItem] = Field(default_factory=list)
    analysis: AnalysisResult | None = None
    verifier: VerifierReport | None = None
    merged: MergedResult = Field(default_factory=MergedResult)
    patch: str = ""
    telemetry: dict[str, Any] = Field(default_factory=dict)


def new_run_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{secrets.token_hex(2)}"


def render_drift_report_md(bundle: RunBundle) -> str:
    lines = [
        f"# Drift report: `{bundle.base_ref}` → `{bundle.head_ref}`",
        "",
        f"Run `{bundle.run_id}` · head commit `{bundle.head_commit[:12]}`",
        "",
    ]
    if not bundle.items:
        lines.append("No drift on the scanned surfaces.")
        return "\n".join(lines) + "\n"

    verdicts = {v.finding_id: v for v in (bundle.verifier.findings if bundle.verifier else [])}
    severity = {a.finding_id: a.severity for a in bundle.merged.assessments}
    edits_per = {}
    for edit in bundle.merged.accepted_edits:
        edits_per[edit.finding_id] = edits_per.get(edit.finding_id, 0) + 1
    lines += [
        "| ID | Surface | Change | Symbol | Doc status | Severity | Verifier | Edits |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for item in bundle.items:
        verdict = verdicts.get(item.finding_id)
        lines.append(
            f"| {item.finding_id} | {item.surface} | {item.change} | `{item.symbol}` "
            f"| {item.kind or '-'} | {severity.get(item.finding_id, '-')} "
            f"| {verdict.verdict + ': ' + verdict.reason if verdict else 'unverified'} "
            f"| {edits_per.get(item.finding_id, 0)} |"
        )
    if bundle.merged.dropped:
        lines += ["", "## Dropped", ""]
        lines += [f"- `{key}`: {reason}" for key, reason in sorted(bundle.merged.dropped.items())]
    if bundle.drift.truncated:
        shown, total = len(bundle.drift.findings), bundle.drift.total_before_cap
        lines += ["", f"_Showing {shown} of {total} findings (capped)._"]
    return "\n".join(lines) + "\n"


def render_changelog_md(bundle: RunBundle) -> str:
    lines = ["## Unreleased", ""]
    lines += [f"- {entry.text}" for entry in bundle.merged.changelog]
    # Deterministic line for every user-facing, non-rejected finding the model
    # did not write an entry for (models omit the changelog list at times).
    written = {entry.finding_id for entry in bundle.merged.changelog}
    items = {item.finding_id: item for item in bundle.items}
    noun = {"public_export": "public API", "cli_subcommand": "CLI subcommand",
            "cli_flag": "CLI flag"}
    for assessment in bundle.merged.assessments:
        item = items.get(assessment.finding_id)
        if item is None or not assessment.user_facing or assessment.finding_id in written:
            continue
        what = f"{noun.get(item.surface, item.surface)} `{item.symbol}`"
        if item.change == "removed":
            lines.append(f"- **Breaking:** Removed {what}.")
        else:
            lines.append(f"- Added {what}.")
    if len(lines) == 2:
        lines.append("- No user-facing changes detected.")
    return "\n".join(lines) + "\n"


def write_run(run_dir: Path, bundle: RunBundle) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)

    def _json(name: str, value: Any) -> None:
        (run_dir / name).write_text(json.dumps(value, indent=2), encoding="utf-8")

    _json("bundle.json", bundle.model_dump(mode="json"))
    _json("drift.json", bundle.drift.model_dump(mode="json"))
    _json("items.json", [i.model_dump(mode="json") for i in bundle.items])
    _json("analysis.json", bundle.analysis.model_dump(mode="json") if bundle.analysis else None)
    _json("verifier.json", bundle.verifier.model_dump(mode="json") if bundle.verifier else None)
    _json("merged.json", bundle.merged.model_dump(mode="json"))
    _json("telemetry.json", bundle.telemetry)
    (run_dir / "patch.diff").write_text(bundle.patch, encoding="utf-8", newline="")
    (run_dir / "DRIFT_REPORT.md").write_text(render_drift_report_md(bundle), encoding="utf-8")
    (run_dir / "CHANGELOG_DRAFT.md").write_text(render_changelog_md(bundle), encoding="utf-8")


def load_run(run_dir: Path) -> RunBundle:
    return RunBundle.model_validate_json((run_dir / "bundle.json").read_text(encoding="utf-8"))
