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


def _unwrap(data: dict[str, Any] | None) -> dict[str, Any] | None:
    """Unwrap OpenMinion's leaked brain envelope (F-015):
    ``{"tool_calls":[{"name":"respond","arguments":{"answer":"<json>"}}]}``."""
    for _ in range(3):
        if not isinstance(data, dict):
            return data
        answer = None
        if "tool_calls" in data:
            for call in data.get("tool_calls") or []:
                arguments = (call or {}).get("arguments") or {}
                if isinstance(arguments, dict) and "answer" in arguments:
                    answer = arguments["answer"]
                    break
        elif "answer" in data and not ({"assessments", "items", "findings"} & data.keys()):
            answer = data["answer"]  # bare 'arguments' object (outer envelope unparseable)
        else:
            return data
        if isinstance(answer, str):
            data = _first_json_object(answer)
        elif isinstance(answer, dict):
            data = answer
        else:
            return None
    return data


def _finding_entries(data: dict) -> list[dict]:
    """Per-finding objects under ``assessments``/``items``, or else the first
    top-level list whose entries carry ``finding_id`` (models vary the key)."""
    for key in ("assessments", "items"):
        value = data.get(key)
        if isinstance(value, list) and value:
            return value
    for key, value in data.items():
        if key in ("edits", "changelog") or not isinstance(value, list) or not value:
            continue
        if all(isinstance(v, dict) and "finding_id" in v for v in value):
            return value
    return []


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


_EDIT_LISTS = ("edits", "doc_edits", "docEdits", "proposed_edits")
_CHANGELOG_KEYS = ("changelog", "changelog_entry", "changelog_entries")


def salvage_analysis(raw: str) -> AnalysisResult | None:
    data = _unwrap(_first_json_object(raw or ""))
    if data is None:
        return None
    try:
        entries = _finding_entries(data)
        if not entries:
            return None
        assessments, edits, changelog = [], [], []
        for item in entries:
            finding_id = item["finding_id"]
            assessments.append(
                {key: item.get(key) for key in ("finding_id", "user_facing", "severity", "note")}
            )
            for raw_edit in _pick(item, _EDIT_LISTS) or []:
                edits.append(_edit(raw_edit, finding_id, len(edits) + 1))
            changelog += _changelog(_pick(item, _CHANGELOG_KEYS), finding_id)
        for raw_edit in _pick(data, _EDIT_LISTS) or []:
            edits.append(_edit(raw_edit, raw_edit.get("finding_id", ""), len(edits) + 1))
        for entry in _pick(data, _CHANGELOG_KEYS) or []:
            changelog += _changelog(entry, entry.get("finding_id", "") if isinstance(entry, dict) else "")
        return AnalysisResult.model_validate(
            {"assessments": assessments, "edits": edits, "changelog": changelog}
        )
    except (ValidationError, KeyError, TypeError, AttributeError):
        return None


def salvage_verifier(raw: str) -> VerifierReport | None:
    data = _unwrap(_first_json_object(raw or ""))
    if data is None:
        return None
    findings = data.get("findings", data.get("items"))
    if not isinstance(findings, list) or not findings:
        return None
    # Edit verdicts may be top-level or nested per finding; a nested REJECT must
    # never vanish (merge would then accept that edit as "unverified").
    edits = list(data.get("edits") or [])
    for finding in findings:
        if isinstance(finding, dict):
            edits += [e for e in (_pick(finding, _EDIT_LISTS) or []) if isinstance(e, dict)]
    try:
        return VerifierReport.model_validate({"findings": findings, "edits": edits})
    except ValidationError:
        return None
