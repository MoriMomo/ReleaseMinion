"""Shared fixtures: a tiny two-version git repo for offline tests."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(repo), *args],
        check=True,
        capture_output=True,
    )


def _write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


_CLI_V1 = (
    "import argparse\n"
    "def build(sub):\n"
    "    run = sub.add_parser(\"run\")\n"
    "    run.add_argument(\"--old-flag\")\n"
    "    run.add_argument(\"--keep-flag\")\n"
)
_GUIDE = (
    "# Guide\n"
    "\n"
    "Call `old_fn` to start, then `keep_fn`.\n"
    "\n"
    "Use `pkg run --old-flag` or `pkg run --keep-flag`.\n"
)


@pytest.fixture
def tiny_repo(tmp_path: Path) -> Path:
    """Git repo with tags ``v1`` and ``v2``; docs are unchanged between them."""
    repo = tmp_path / "tiny"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _write(repo, "src/pkg/__init__.py", '__all__ = ["old_fn", "keep_fn"]\n'
           "def old_fn():\n    return 1\n\ndef keep_fn():\n    return 2\n")
    _write(repo, "src/pkg/cli.py", _CLI_V1)
    _write(repo, "docs/guide.md", _GUIDE)
    _write(repo, "README.md", "# pkg\n\nSee `keep_fn`.\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "v1")
    _git(repo, "tag", "v1")

    _write(repo, "src/pkg/__init__.py", '__all__ = ["new_fn", "keep_fn"]\n'
           "def new_fn():\n    return 1\n\ndef keep_fn():\n    return 2\n")
    _write(repo, "src/pkg/cli.py", _CLI_V1.replace("--old-flag", "--new-flag"))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "v2")
    _git(repo, "tag", "v2")
    return repo
