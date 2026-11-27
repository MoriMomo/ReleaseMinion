"""Deterministic salvage of model replies that missed the exact ``output_type`` shape.

Live DeepSeek replies were valid JSON in a *natural* per-item shape
(``{"items":[{finding_id, severity, note, edits:[{file, ...}]}]}``), sometimes
behind a ``"<agent>: "`` prefix or a code fence. This maps those shapes onto the
canonical schemas and validates them; anything else returns ``None`` (and the
caller falls back to a repair run). Nothing is invented: missing required
fields fail validation.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from .schemas import AnalysisResult, VerifierReport

_EDIT_ALIASES = {
    "target_file": ("target_file", "file", "path", "target"),
    "old_text": ("old_text", "old", "find"),
    "new_text": ("new_text", "new", "replace"),
    "rationale": ("rationale", "reason", "why"),
}


def _first_json_object(raw: str) -> dict[str, Any] | None:
    decoder = json.JSONDecoder()
    start = raw.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(raw, start)
        except json.JSONDecodeError:
            start = raw.find("{", start + 1)
            continue
        return value if isinstance(value, dict) else None
    return None


def _pick(source: dict, keys: tuple[str, ...], default: Any = None) -> Any:
    for key in keys:
        if key in source:
            return source[key]
    return default


def _edit(raw_edit: dict, finding_id: str, index: int) -> dict:
    edit = {field: _pick(raw_edit, keys) for field, keys in _EDIT_ALIASES.items()}
    edit["rationale"] = edit["rationale"] or ""
    edit["finding_id"] = raw_edit.get("finding_id", finding_id)
    edit["edit_id"] = raw_edit.get("edit_id", f"E{index:02d}")
    return edit


def _changelog(value: Any, finding_id: str) -> list[dict]:
    texts = value if isinstance(value, list) else [value] if value else []
    out = []
    for text in texts:
        if isinstance(text, dict):
            out.append({"finding_id": text.get("finding_id", finding_id), "text": text.get("text", "")})
        elif isinstance(text, str) and text.strip():
            out.append({"finding_id": finding_id, "text": text.strip()})
    return out


def salvage_analysis(raw: str) -> AnalysisResult | None:
    data = _first_json_object(raw or "")
    if data is None:
        return None
    try:
        entries = data.get("assessments", data.get("items"))
        if not isinstance(entries, list) or not entries:
            return None
        assessments, edits, changelog = [], [], []
        for item in entries:
            finding_id = item["finding_id"]
            assessments.append(
                {key: item.get(key) for key in ("finding_id", "user_facing", "severity", "note")}
            )
            for raw_edit in item.get("edits") or []:
                edits.append(_edit(raw_edit, finding_id, len(edits) + 1))
            changelog += _changelog(item.get("changelog"), finding_id)
        for raw_edit in data.get("edits") or []:
            edits.append(_edit(raw_edit, raw_edit.get("finding_id", ""), len(edits) + 1))
        for entry in data.get("changelog") or []:
            changelog += _changelog(entry, entry.get("finding_id", "") if isinstance(entry, dict) else "")
        return AnalysisResult.model_validate(
            {"assessments": assessments, "edits": edits, "changelog": changelog}
        )
    except (ValidationError, KeyError, TypeError, AttributeError):
        return None


def salvage_verifier(raw: str) -> VerifierReport | None:
    data = _first_json_object(raw or "")
    if data is None:
        return None
    findings = data.get("findings", data.get("items"))
    try:
        return VerifierReport.model_validate(
            {"findings": findings or [], "edits": data.get("edits") or []}
        ) if isinstance(findings, list) and findings else None
    except ValidationError:
        return None
