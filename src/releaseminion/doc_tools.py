"""Read-only, bounded evidence tools for the analyst and verifier.

Every read goes through git objects at a named ref (never the working tree), so
what the model sees matches the refs being analyzed. Outputs are size-capped.
"""

from __future__ import annotations

import ast
import json

from .collectors import _GitError, _list_files, _read_blobs
from .crosscheck import DocHit, collect_doc_texts
from .merge import is_unsafe_path


def read_doc_excerpt(
    repo: str,
    ref: str,
    path: str,
    symbol: str,
    context: int = 6,
    max_chars: int = 4000,
) -> str:
    """Numbered lines around each mention of ``symbol`` in one doc at ``ref``."""
    if is_unsafe_path(path):
        return "invalid path"
    text = _read_blobs(repo, ref, [path]).get(path)
    if text is None:
        return "file not found"
    lines = text.splitlines()
    keep: set[int] = set()
    for index, line in enumerate(lines):
        if symbol in line:
            keep.update(range(max(0, index - context), min(len(lines), index + context + 1)))
    if not keep:
        return "no mention"
    out = "\n".join(f"{i + 1}: {lines[i]}" for i in sorted(keep))
    return out[:max_chars]


def read_source_symbol(
    repo: str, ref: str, symbol: str, package_root: str, max_chars: int = 4000
) -> str:
    """Source of the top-level ``def``/``class`` named ``symbol`` at ``ref``."""
    try:
        paths = _list_files(repo, ref, package_root, ".py")
    except _GitError:
        return "not found"
    for path, source in sorted(_read_blobs(repo, ref, paths).items()):
        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError:
            continue
        for node in tree.body:
            is_def = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            if is_def and node.name == symbol:
                segment = ast.get_source_segment(source, node) or ""
                return f"{path}:{node.lineno}\n{segment}"[:max_chars]
    return "not found"


def search_docs(
    repo: str, ref: str, term: str, docs_root: str = "docs", limit: int = 20
) -> list[DocHit]:
    """Literal ``term`` hits (path, line) across head-ref docs."""
    hits: list[DocHit] = []
    for path, text in sorted(collect_doc_texts(repo, ref, docs_root).items()):
        for number, line in enumerate(text.splitlines(), start=1):
            if term in line:
                hits.append(DocHit(path=path, line=number, text=line.strip()[:200]))
                if len(hits) >= limit:
                    return hits
    return hits


def make_read_tools(
    repo: str, base_ref: str, head_ref: str, package_root: str, docs_root: str
) -> list:
    """OpenMinion ``@tool`` closures bound to this repo and ref pair."""
    from openminion import tool

    @tool(name="doc_excerpt", min_scope="READ_ONLY", idempotent=True)
    def doc_excerpt(path: str, symbol: str) -> str:
        """Lines around each mention of symbol in one doc file at the head ref."""
        return read_doc_excerpt(repo, head_ref, path, symbol)

    @tool(name="source_symbol", min_scope="READ_ONLY", idempotent=True)
    def source_symbol(symbol: str, side: str) -> str:
        """Source of a top-level function/class; side is "base" or "head"."""
        ref = base_ref if side == "base" else head_ref
        return read_source_symbol(repo, ref, symbol, package_root)

    @tool(name="doc_search", min_scope="READ_ONLY", idempotent=True)
    def doc_search(term: str) -> str:
        """JSON list of {path, line, text} where term appears in head-ref docs."""
        return json.dumps(
            [hit.model_dump() for hit in search_docs(repo, head_ref, term, docs_root)]
        )

    return [doc_excerpt, source_symbol, doc_search]
