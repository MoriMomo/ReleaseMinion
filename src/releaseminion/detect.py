"""Auto-detection for ``releaseminion check``: repo, release range, package, docs."""

from __future__ import annotations

import posixpath
import re
import subprocess
import tomllib
from pathlib import Path

from .collectors import _git, _GitError

_NO_TAG = (
    "No release tag found before HEAD. "
    "Run: releaseminion check <BASE>  (a tag, branch or commit)"
)


_NOT_PACKAGES = frozenset({"tests", "test", "docs", "doc", "examples", "example", "scripts",
                           "benchmarks", "build", "dist", "tools"})


def ensure_ref(repo: str, ref: str) -> str:
    """Resolve ``ref`` to a commit, or raise a DetectError naming it."""
    try:
        return _commit(repo, ref)
    except _GitError as exc:
        raise DetectError(f"Unknown ref {ref!r} (not a tag, branch or commit here).") from exc


def ensure_dir(repo: str, ref: str, path: str, option: str) -> None:
    """A user-supplied --package-root / --docs-root must exist at ``ref``."""
    if path not in (".", "") and not _exists_dir(repo, ref, path):
        raise DetectError(f"{option} {path!r} not found at {ref}.")


class DetectError(Exception):
    """A user-facing detection problem; the message says what to do."""


def repo_root(start: Path) -> Path:
    proc = subprocess.run(
        ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
        check=False, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise DetectError("Not inside a git repository. cd into your project and run again.")
    return Path(proc.stdout.strip())


def _commit(repo: str, rev: str) -> str:
    return _git(repo, "rev-parse", f"{rev}^{{commit}}").strip()


def _describe(repo: str, rev: str) -> str | None:
    try:
        return _git(repo, "describe", "--tags", "--abbrev=0", rev).strip() or None
    except _GitError:
        return None


def default_base(repo: str, head: str = "HEAD") -> str:
    """Newest tag reachable from ``head`` that does not point at ``head`` itself."""
    try:
        head_commit = _commit(repo, head)
    except _GitError as exc:
        raise DetectError(f"Unknown ref {head!r}.") from exc
    tag = _describe(repo, head)
    if tag and _commit(repo, tag) == head_commit:
        tag = _describe(repo, f"{head_commit}^")  # skip tags on HEAD itself
    if not tag:
        raise DetectError(_NO_TAG)
    return tag


def _exists_dir(repo: str, ref: str, path: str) -> bool:
    try:
        return bool(_git(repo, "ls-tree", "-d", "--name-only", ref, path.rstrip("/")).strip())
    except _GitError:
        return False


def _has_init(repo: str, ref: str, path: str) -> bool:
    try:
        return bool(_git(repo, "ls-tree", "--name-only", ref, f"{path}/__init__.py").strip())
    except _GitError:
        return False


def _pyproject(repo: str, ref: str) -> dict:
    try:
        return tomllib.loads(_git(repo, "show", f"{ref}:pyproject.toml"))
    except (_GitError, tomllib.TOMLDecodeError):
        return {}


def detect_package_root(repo: str, ref: str) -> str:
    data = _pyproject(repo, ref)
    tool = data.get("tool", {})
    names = [str(data.get("project", {}).get("name", "") or ""),
             str(tool.get("poetry", {}).get("name", "") or "")]
    names = [re.sub(r"[-.]", "_", n.lower()) for n in names if n]
    where = tool.get("setuptools", {}).get("packages", {}).get("find", {}).get("where", [])
    if isinstance(where, str):
        where = [where]

    # Explicit declarations first (hatch wheel packages, poetry packages).
    preferred = [str(p) for p in tool.get("hatch", {}).get("build", {}).get("targets", {})
                 .get("wheel", {}).get("packages", [])]
    for pkg in tool.get("poetry", {}).get("packages", []) or []:
        if isinstance(pkg, dict) and pkg.get("include"):
            preferred.append(f"{pkg.get('from', '.')}/{pkg['include']}")
    for name in names:
        preferred += [f"{w}/{name}" for w in where] + [f"src/{name}", name]
    preferred = [posixpath.normpath(p.replace("\\", "/")) for p in preferred]
    found = [p for p in dict.fromkeys(preferred) if _has_init(repo, ref, p)]
    if len(found) == 1:
        return found[0]

    if not found:
        # Scan: top-level packages (not tests/docs/...) and src/<pkg>.
        listing = _git(repo, "ls-tree", "-r", "--name-only", ref).splitlines()
        found = sorted({
            posixpath.dirname(p)
            for p in listing
            if p.endswith("/__init__.py")
            and (p.count("/") == 1 and p.split("/")[0] not in _NOT_PACKAGES
                 or p.count("/") == 2 and p.startswith("src/"))
        })
        if len(found) == 1:
            return found[0]

    if not found:
        raise DetectError(
            "Could not find your Python package. Pass --package-root <path> "
            "(the folder with your package's __init__.py)."
        )
    shown = ", ".join(found[:5])
    raise DetectError(f"Found several packages ({shown}). Pass --package-root <path>.")


def detect_docs_root(repo: str, ref: str) -> str:
    return "docs" if _exists_dir(repo, ref, "docs") else "."


def ensure_excluded(repo: str, entry: str = ".releaseminion/") -> None:
    """Hide ReleaseMinion's run folder via .git/info/exclude (never .gitignore)."""
    git_dir = Path(_git(repo, "rev-parse", "--absolute-git-dir").strip())
    exclude = git_dir / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if entry not in text.splitlines():
        prefix = "" if not text or text.endswith("\n") else "\n"
        exclude.write_text(text + prefix + entry + "\n", encoding="utf-8")
