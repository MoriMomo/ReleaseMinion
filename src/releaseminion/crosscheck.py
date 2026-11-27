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


def _line_matches(surface: str, symbol: str, line: str) -> bool:
    if surface == "cli_flag":
        pattern = r"(?<![A-Za-z0-9-])" + re.escape(symbol) + r"(?![A-Za-z0-9-])"
        return re.search(pattern, line) is not None
    if surface == "public_export":
        sym = re.escape(symbol)
        if re.search(r"(?<![A-Za-z0-9_])" + sym + r"\(", line):
            return True
        return any(
            re.fullmatch(sym + r"(\(.*\))?", span.strip())
            for span in _BACKTICK_SPAN.findall(line)
        )
    if surface == "cli_subcommand":
        word = r"(?<![A-Za-z0-9_-])" + re.escape(symbol) + r"(?![A-Za-z0-9_-])"
        return any(re.search(word, span) for span in _BACKTICK_SPAN.findall(line))
    return False


def find_mentions(docs: dict[str, str], surface: str, symbol: str) -> list[DocHit]:
    """Every line in ``docs`` that literally mentions ``symbol`` on ``surface``."""
    hits: list[DocHit] = []
    for path in sorted(docs):
        for number, line in enumerate(docs[path].splitlines(), start=1):
            if _line_matches(surface, symbol, line):
                hits.append(
                    DocHit(path=path, line=number, text=line.strip()[:_MAX_HIT_TEXT])
                )
    return hits


def _head_items(head: RefFacts, surface: str) -> list[str]:
    return {
        "public_export": head.public_exports,
        "cli_subcommand": head.cli_subcommands,
        "cli_flag": head.cli_flags,
    }.get(surface, [])


def _candidate_doc(
    docs: dict[str, str], head: RefFacts, surface: str, symbol: str
) -> str | None:
    counts: dict[str, int] = {}
    for other in _head_items(head, surface):
        if other == symbol:
            continue
        for hit in find_mentions(docs, surface, other):
            counts[hit.path] = counts.get(hit.path, 0) + 1
    if not counts:
        return None
    return min(counts, key=lambda p: (-counts[p], p))


def cross_check(
    report: DriftReport, head: RefFacts, head_docs: dict[str, str]
) -> list[DocFinding]:
    """Locate doc drift for each code-surface finding in ``report`` (not mutated)."""
    results: list[DocFinding] = []
    for finding in report.findings:
        if finding.surface == "doc_symbol_ref":
            continue
        hits = find_mentions(head_docs, finding.surface, finding.symbol)
        if finding.change == "removed" and hits:
            results.append(
                DocFinding(
                    kind="stale_doc_ref",
                    surface=finding.surface,
                    symbol=finding.symbol,
                    hits=hits,
                )
            )
        elif finding.change == "added" and not hits:
            results.append(
                DocFinding(
                    kind="undocumented_surface",
                    surface=finding.surface,
                    symbol=finding.symbol,
                    candidate_doc=_candidate_doc(
                        head_docs, head, finding.surface, finding.symbol
                    ),
                )
            )
    return results
