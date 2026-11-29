import subprocess
from pathlib import Path

import pytest

from releaseminion.detect import (
    DetectError,
    default_base,
    detect_docs_root,
    detect_package_root,
    ensure_excluded,
    repo_root,
)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(repo), *args],
                   check=True, capture_output=True)


def _py_repo(tmp_path: Path, files: dict[str, str], tags=(), extra_commit=False) -> Path:
    repo = tmp_path / "proj"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c1")
    for i, tag in enumerate(tags):
        if i:
            _git(repo, "commit", "-q", "--allow-empty", "-m", f"c{i + 1}")
        _git(repo, "tag", tag)
    if extra_commit:
        _git(repo, "commit", "-q", "--allow-empty", "-m", "wip")
    return repo


SRC = {"pyproject.toml": '[project]\nname = "Acme-SDK"\n', "src/acme_sdk/__init__.py": "",
       "docs/a.md": "# a\n"}


def test_repo_root_from_subdirectory(tmp_path):
    repo = _py_repo(tmp_path, SRC)
    assert repo_root(repo / "src" / "acme_sdk").resolve() == repo.resolve()


def test_repo_root_outside_git_raises(tmp_path):
    with pytest.raises(DetectError, match="Not inside a git repository"):
        repo_root(tmp_path)


def test_default_base_picks_newest_tag_before_head(tmp_path):
    repo = _py_repo(tmp_path, SRC, tags=("v1", "v2"), extra_commit=True)
    assert default_base(str(repo)) == "v2"


def test_default_base_skips_tag_on_head(tmp_path):
    repo = _py_repo(tmp_path, SRC, tags=("v1", "v2"))
    assert default_base(str(repo)) == "v1"


def test_default_base_no_tags_raises(tmp_path):
    repo = _py_repo(tmp_path, SRC)
    with pytest.raises(DetectError, match="releaseminion check <BASE>"):
        default_base(str(repo))


def test_default_base_only_tag_is_head_raises(tmp_path):
    repo = _py_repo(tmp_path, SRC, tags=("v1",))
    with pytest.raises(DetectError, match="releaseminion check <BASE>"):
        default_base(str(repo))


def test_detect_src_layout(tmp_path):
    assert detect_package_root(str(_py_repo(tmp_path, SRC)), "HEAD") == "src/acme_sdk"


def test_detect_flat_layout(tmp_path):
    repo = _py_repo(tmp_path, {"pyproject.toml": '[project]\nname = "acme"\n', "acme/__init__.py": ""})
    assert detect_package_root(str(repo), "HEAD") == "acme"


def test_detect_setuptools_where(tmp_path):
    files = {"pyproject.toml": '[project]\nname = "x"\n[tool.setuptools.packages.find]\nwhere = ["lib"]\n',
             "lib/x/__init__.py": ""}
    assert detect_package_root(str(_py_repo(tmp_path, files)), "HEAD") == "lib/x"


def test_detect_ambiguous_raises_with_candidates(tmp_path):
    repo = _py_repo(tmp_path, {"src/a/__init__.py": "", "src/b/__init__.py": ""})
    with pytest.raises(DetectError) as exc:
        detect_package_root(str(repo), "HEAD")
    msg = str(exc.value)
    assert "src/a" in msg and "src/b" in msg and "--package-root" in msg


def test_detect_none_raises(tmp_path):
    repo = _py_repo(tmp_path, {"README.md": "# x\n"})
    with pytest.raises(DetectError, match="Could not find your Python package"):
        detect_package_root(str(repo), "HEAD")


def test_detect_docs_root(tmp_path):
    assert detect_docs_root(str(_py_repo(tmp_path, SRC)), "HEAD") == "docs"


def test_ensure_excluded_idempotent(tmp_path):
    repo = _py_repo(tmp_path, SRC)
    ensure_excluded(str(repo))
    ensure_excluded(str(repo))
    text = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert text.count(".releaseminion/") == 1
    assert not (repo / ".gitignore").exists()


def test_detect_where_dot_not_ambiguous(tmp_path):
    """Review Important 2: where=["."] produced './mypkg' and 'mypkg'."""
    files = {"pyproject.toml": '[project]\nname = "mypkg"\n[tool.setuptools.packages.find]\nwhere = ["."]\n',
             "mypkg/__init__.py": ""}
    assert detect_package_root(str(_py_repo(tmp_path, files)), "HEAD") == "mypkg"


def test_detect_poetry_flat_layout(tmp_path):
    """Review Important 3: classic Poetry projects have no [project] table."""
    files = {"pyproject.toml": '[tool.poetry]\nname = "acme-tool"\n', "acme_tool/__init__.py": "",
             "tests/__init__.py": ""}
    assert detect_package_root(str(_py_repo(tmp_path, files)), "HEAD") == "acme_tool"


def test_detect_import_name_differs_from_dist_name(tmp_path):
    """Review Important 3: beautifulsoup4 -> bs4/ (single top-level package)."""
    files = {"pyproject.toml": '[project]\nname = "beautifulsoup4"\n', "bs4/__init__.py": "",
             "tests/__init__.py": "", "docs/conf.py": ""}
    assert detect_package_root(str(_py_repo(tmp_path, files)), "HEAD") == "bs4"
