"""Stage 1 deterministic collectors.

Extract structured public-surface facts from a single git ref of a target repo,
without importing that ref's code. File contents are read with a single
``git cat-file --batch`` pass (not one ``git show`` per file), so a snapshot of a
2,000+ file package costs a couple of subprocesses rather than thousands. Parsing
is static (:mod:`ast` / line scans), so a collector run is safe and version
agnostic regardless of which ref is checked out in the working tree.

Three surfaces are collected:

* public exports   -- ``__all__`` string entries in the package's modules
* CLI surface      -- argparse subcommand names and ``--flag`` option strings
* doc symbol refs  -- exported symbol names referenced in Markdown docs

The output is a :class:`RefFacts` snapshot; :mod:`releaseminion.delta` diffs two
snapshots into a drift report.
"""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import PurePosixPath

from pydantic import BaseModel, Field

# A git blob path inside the repo is POSIX-style regardless of host OS.
_DEFAULT_PACKAGE_ROOT = "src/openminion"
_DEFAULT_DOCS_ROOT = "docs"

_FLAG_RE = re.compile(r"(--[a-zA-Z][a-zA-Z0-9-]+)")


class RefFacts(BaseModel):
    """Structured public-surface snapshot for one git ref."""

    ref: str
    package_root: str
    public_exports: list[str] = Field(default_factory=list)
    cli_subcommands: list[str] = Field(default_factory=list)
    cli_flags: list[str] = Field(default_factory=list)
    doc_symbol_refs: list[str] = Field(default_factory=list)


class _GitError(RuntimeError):
    """A git invocation failed; carries the stderr for the CLI to surface."""


def _git(repo: str, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", repo, *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise _GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def _list_files(repo: str, ref: str, root: str, suffix: str) -> list[str]:
    """List tracked files under ``root`` ending in ``suffix`` at ``ref``."""
    out = _git(repo, "ls-tree", "-r", "--name-only", ref, root)
    return [
        line.strip()
        for line in out.splitlines()
        if line.strip().endswith(suffix)
    ]


def _read_blobs(repo: str, ref: str, paths: list[str]) -> dict[str, str]:
    """Read many blob contents at ``ref`` in a single ``git cat-file --batch`` pass.

    Returns a ``path -> decoded text`` map. A path whose blob is missing or
    binary-undecodable is simply omitted, matching the previous per-file
    skip-on-error behavior without aborting the whole snapshot.
    """
    if not paths:
        return {}
    stdin = "".join(f"{ref}:{p}\n" for p in paths)
    proc = subprocess.run(
        ["git", "-C", repo, "cat-file", "--batch"],
        check=False,
        input=stdin.encode("utf-8"),
        capture_output=True,
    )
    if proc.returncode != 0:
        raise _GitError(
            "git cat-file --batch failed: "
            + proc.stderr.decode("utf-8", "replace").strip()
        )

    # --batch output per request: "<oid> <type> <size>\n<raw bytes>\n"
    # (or "<object> missing\n" when absent). Parse against our ordered paths.
    out = proc.stdout
    result: dict[str, str] = {}
    pos = 0
    for path in paths:
        nl = out.find(b"\n", pos)
        if nl == -1:
            break
        header = out[pos:nl].decode("utf-8", "replace")
        pos = nl + 1
        if header.endswith(" missing") or header == "missing":
            continue
        parts = header.split()
        try:
            size = int(parts[-1])
        except (ValueError, IndexError):
            continue
        raw = out[pos : pos + size]
        pos += size + 1  # skip the trailing newline git adds after content
        result[path] = raw.decode("utf-8", "replace")
    return result


def _collect_public_exports(py_blobs: dict[str, str]) -> list[str]:
    """Static ``__all__`` string entries across the package's modules."""
    exports: set[str] = set()
    for path, source in py_blobs.items():
        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError:
            # A ref may contain a module this parser's Python can't parse;
            # skip it rather than abort the whole snapshot.
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if "__all__" not in targets:
                continue
            for element in _literal_str_elements(node.value):
                exports.add(element)
    return sorted(exports)


def _literal_str_elements(value: ast.expr) -> list[str]:
    """Return string constants from a list/tuple/set literal, ignoring splats."""
    if not isinstance(value, (ast.List, ast.Tuple, ast.Set)):
        return []
    found: list[str] = []
    for element in value.elts:
        if isinstance(element, ast.Constant) and isinstance(element.value, str):
            found.append(element.value)
    return found


def _collect_cli_surface(
    py_blobs: dict[str, str]
) -> tuple[list[str], list[str]]:
    """argparse subcommand names and ``--flag`` option strings across cli modules."""
    subcommands: set[str] = set()
    flags: set[str] = set()
    for path, source in py_blobs.items():
        name = PurePosixPath(path).name
        if name not in {"cli.py", "__main__.py"} and "cli" not in path:
            continue
        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            method = func.attr if isinstance(func, ast.Attribute) else ""
            if method == "add_parser":
                name_arg = _first_str_arg(node)
                if name_arg:
                    subcommands.add(name_arg)
            elif method == "add_argument":
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        for flag in _FLAG_RE.findall(arg.value):
                            flags.add(flag)
    return sorted(subcommands), sorted(flags)


def _first_str_arg(node: ast.Call) -> str | None:
    for arg in node.args:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return arg.value
    return None


def _collect_doc_symbol_refs(
    md_blobs: dict[str, str], exports: list[str]
) -> list[str]:
    """Exported symbols that appear verbatim in Markdown docs at this ref."""
    if not exports:
        return []
    export_set = set(exports)
    referenced: set[str] = set()
    word_re = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
    for text in md_blobs.values():
        for word in word_re.findall(text):
            if word in export_set:
                referenced.add(word)
    return sorted(referenced)


def collect_ref_facts(
    repo: str,
    ref: str,
    *,
    package_root: str = _DEFAULT_PACKAGE_ROOT,
    docs_root: str = _DEFAULT_DOCS_ROOT,
) -> RefFacts:
    """Collect the full structured snapshot for one git ref.

    Reads every ``.py`` blob under ``package_root`` and every ``.md`` blob under
    ``docs_root`` in two ``git cat-file --batch`` passes, then parses statically.
    """
    py_paths = _list_files(repo, ref, package_root, ".py")
    py_blobs = _read_blobs(repo, ref, py_paths)

    try:
        md_paths = _list_files(repo, ref, docs_root, ".md")
    except _GitError:
        # A ref may predate the docs directory.
        md_paths = []
    md_blobs = _read_blobs(repo, ref, md_paths)

    exports = _collect_public_exports(py_blobs)
    subcommands, flags = _collect_cli_surface(py_blobs)
    doc_refs = _collect_doc_symbol_refs(md_blobs, exports)
    return RefFacts(
        ref=ref,
        package_root=package_root,
        public_exports=exports,
        cli_subcommands=subcommands,
        cli_flags=flags,
        doc_symbol_refs=doc_refs,
    )
