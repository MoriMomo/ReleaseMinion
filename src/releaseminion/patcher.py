"""Deterministic edit validation and unified-diff building.

The model proposes structured edits (``old_text`` -> ``new_text``); Python decides
whether each one applies cleanly and renders the diff. ``old_text`` must occur
exactly once. Matching ignores CRLF vs LF, and the edited file keeps its own
dominant line ending, so Windows docs stay CRLF.
"""

from __future__ import annotations

import difflib
import re

from .schemas import DocEdit


class EditError(ValueError):
    """An edit cannot be applied to the given text."""


def _pattern(old_text: str) -> re.Pattern[str]:
    normalized = old_text.replace("\r\n", "\n")
    return re.compile(re.escape(normalized).replace("\\\n", "\r?\n"))


def locate(text: str, old_text: str) -> tuple[int, int]:
    """Char span of the single occurrence of ``old_text`` in ``text``."""
    if not old_text:
        raise EditError("old_text is empty")
    matches = list(_pattern(old_text).finditer(text))
    if not matches:
        raise EditError("old_text not found")
    if len(matches) > 1:
        raise EditError(f"old_text matches {len(matches)} times")
    return matches[0].span()


def _uses_crlf(text: str) -> bool:
    crlf = text.count("\r\n")
    return crlf > 0 and crlf >= text.count("\n") - crlf


def apply_to_text(text: str, edit: DocEdit) -> str:
    """Replace the single match of ``edit.old_text`` with ``edit.new_text``."""
    start, end = locate(text, edit.old_text)
    new_text = edit.new_text.replace("\r\n", "\n")
    if _uses_crlf(text):
        new_text = new_text.replace("\n", "\r\n")
    return text[:start] + new_text + text[end:]


def build_patch(
    edits: list[DocEdit], files: dict[str, str]
) -> tuple[str, dict[str, str]]:
    """Apply ``edits`` in order per file; return (unified diff, {edit_id: reason})."""
    rejected: dict[str, str] = {}
    updated: dict[str, str] = {}
    for edit in edits:
        current = updated.get(edit.target_file, files.get(edit.target_file))
        if current is None:
            rejected[edit.edit_id] = "target file not found"
            continue
        try:
            updated[edit.target_file] = apply_to_text(current, edit)
        except EditError as exc:
            rejected[edit.edit_id] = str(exc)

    chunks: list[str] = []
    for path in sorted(updated):
        chunks.extend(
            difflib.unified_diff(
                files[path].splitlines(keepends=True),
                updated[path].splitlines(keepends=True),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
            )
        )
    return "".join(chunks), rejected
