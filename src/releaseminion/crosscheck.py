"""Deterministic code-vs-docs cross-check at the head ref.

The drift report says *what* changed between two refs. This module says *where
the docs are now wrong*:

* ``stale_doc_ref``        -- removed between the refs, still mentioned in head docs
* ``undocumented_surface`` -- added between the refs, mentioned nowhere in head docs

Each result carries file/line hits, or a best candidate doc, so the model never
has to guess an edit target. Matching is literal (backticked names, ``--flag``
tokens); no model is involved.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from .collectors import RefFacts, _git, _GitError, _list_files, _read_blobs
from .delta import DriftReport

_ROOT_DOCS = ("README.md", "CHANGELOG.md")
# History, not documentation: counts as "documented", never stale or an edit target.
_HISTORY_DOCS = frozenset({"CHANGELOG.md"})
_BACKTICK_SPAN = re.compile(r"`([^`\n]+)`")
_MAX_HIT_TEXT = 200


class DocHit(BaseModel):
    path: str
    line: int  # 1-based
    text: str


class DocFinding(BaseModel):
    kind: Literal["stale_doc_ref", "undocumented_surface"]
    surface: str
    symbol: str
    hits: list[DocHit] = Field(default_factory=list)
    candidate_doc: str | None = None


def collect_doc_texts(repo: str, ref: str, docs_root: str = "docs") -> dict[str, str]:
    """Markdown under ``docs_root`` plus root README.md / CHANGELOG.md at ``ref``."""
    try:
        paths = _list_files(repo, ref, docs_root, ".md")
    except _GitError:
        paths = []
    root_listing = _git(repo, "ls-tree", "--name-only", ref).splitlines()
    paths += [p for p in _ROOT_DOCS if p in root_listing and p not in paths]
    return _read_blobs(repo, ref, paths)


_FLAG_TOKEN = re.compile(r"(?<![A-Za-z0-9-])(--[A-Za-z0-9][A-Za-z0-9-]*)")
_CALL_TOKEN = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)\(")
_SPAN_NAME = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(\(.*\))?")
_SPAN_WORD = re.compile(r"(?<![A-Za-z0-9_-])([A-Za-z0-9_][A-Za-z0-9_-]*)")


def _mention_tokens(surface: str, line: str) -> set[str]:
    """Every symbol this line literally mentions on ``surface`` (one regex pass)."""
    if surface == "cli_flag":
        return set(_FLAG_TOKEN.findall(line))
    if surface == "public_export":
        tokens = set(_CALL_TOKEN.findall(line))
        for span in _BACKTICK_SPAN.findall(line):
            match = _SPAN_NAME.fullmatch(span.strip())
            if match:
                tokens.add(match.group(1))
        return tokens
    if surface == "cli_subcommand":
        return {w for span in _BACKTICK_SPAN.findall(line) for w in _SPAN_WORD.findall(span)}
    return set()


_IDENT = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_])")


def _index(docs: dict[str, str], surface: str) -> list[tuple[str, int, str, set[str]]]:
    """Per-line mention tokens. Inside fenced code blocks every identifier counts
    for ``public_export`` (``from pkg import X`` examples are where stale docs hide)."""
    index = []
    for path in sorted(docs):
        in_fence = False
        for number, line in enumerate(docs[path].splitlines(), start=1):
            if line.lstrip().startswith(("```", "~~~")):
                in_fence = not in_fence
                continue
            tokens = _mention_tokens(surface, line)
            if in_fence and surface == "public_export":
                tokens |= set(_IDENT.findall(line))
            index.append((path, number, line, tokens))
    return index


def _hits_from_index(index, symbol: str) -> list[DocHit]:
    return [
        DocHit(path=path, line=number, text=line.strip()[:_MAX_HIT_TEXT])
        for path, number, line, tokens in index
        if symbol in tokens
    ]


def find_mentions(docs: dict[str, str], surface: str, symbol: str) -> list[DocHit]:
    """Every line in ``docs`` that literally mentions ``symbol`` on ``surface``."""
    return _hits_from_index(_index(docs, surface), symbol)


def _head_items(head: RefFacts, surface: str) -> list[str]:
    return {
        "public_export": head.public_exports,
        "cli_subcommand": head.cli_subcommands,
        "cli_flag": head.cli_flags,
    }.get(surface, [])


def _candidate_doc(index, head: RefFacts, surface: str, symbol: str) -> str | None:
    """Doc with the most mentions of *other* head items on the same surface."""
    others = set(_head_items(head, surface)) - {symbol}
    counts: dict[str, int] = {}
    for path, _number, _line, tokens in index:
        if path in _HISTORY_DOCS:
            continue
        found = len(tokens & others)
        if found:
            counts[path] = counts.get(path, 0) + found
    if not counts:
        return None
    return min(counts, key=lambda p: (-counts[p], p))


def cross_check(
    report: DriftReport, head: RefFacts, head_docs: dict[str, str]
) -> list[DocFinding]:
    """Locate doc drift for each code-surface finding in ``report`` (not mutated)."""
    indexes: dict[str, list] = {}
    results: list[DocFinding] = []
    for finding in report.findings:
        if finding.surface == "doc_symbol_ref":
            continue
        index = indexes.setdefault(finding.surface, _index(head_docs, finding.surface))
        hits = _hits_from_index(index, finding.symbol)
        stale = [h for h in hits if h.path not in _HISTORY_DOCS]
        if finding.change == "removed" and stale:
            results.append(
                DocFinding(
                    kind="stale_doc_ref",
                    surface=finding.surface,
                    symbol=finding.symbol,
                    hits=stale,
                )
            )
        elif finding.change == "added" and not hits:
            results.append(
                DocFinding(
                    kind="undocumented_surface",
                    surface=finding.surface,
                    symbol=finding.symbol,
                    candidate_doc=_candidate_doc(
                        index, head, finding.surface, finding.symbol
                    ),
                )
            )
    return results
