import subprocess

import openminion
import pytest
from typer.testing import CliRunner

from releaseminion import pipeline
from releaseminion.cli import app
from releaseminion.demo_repo import make_demo_repo
from releaseminion.schemas import (
    AnalysisResult,
    DocEdit,
    EditVerdict,
    FindingAssessment,
    FindingVerdict,
    VerifierReport,
)
from releaseminion.userconfig import PRESETS, UserConfig, save_user_config

runner = CliRunner()


@pytest.fixture
def demo(tmp_path, monkeypatch):
    for var in ("OPENMINION_HOME", "OPENMINION_DATA_ROOT", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(var, raising=False)  # restored after the test (check sets them)
    monkeypatch.setenv("RELEASEMINION_HOME", str(tmp_path / "home"))
    repo = make_demo_repo(tmp_path / "demo")
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(repo),
                    "commit", "-q", "--allow-empty", "-m", "wip"], check=True)
    monkeypatch.chdir(repo)
    return repo


def _configure():
    p = PRESETS["deepseek"]
    save_user_config(UserConfig(provider="deepseek", base_url=p.base_url, model=p.model,
                                key_env=p.key_env, api_key="sk-test"))


def _fake_analysis(monkeypatch):
    def _run(items, tools, **kwargs):
        item = next(i for i in items if i.symbol == "--timeout")
        edit = DocEdit(edit_id="E01", finding_id=item.finding_id, target_file="docs/cli.md",
                       old_text="--timeout 5", new_text="--timeout-seconds 5", rationale="renamed")
        analysis = AnalysisResult(
            assessments=[FindingAssessment(finding_id=item.finding_id, user_facing=True,
                                           severity="high", note="")],
            edits=[edit], changelog=[])
        verifier = VerifierReport(
            findings=[FindingVerdict(finding_id=item.finding_id, verdict="CONFIRMED", reason="ok")],
            edits=[EditVerdict(edit_id="E01", verdict="ACCEPT", reason="ok")])
        return analysis, verifier, {"runs": []}

    monkeypatch.setattr(pipeline.agent, "run_analysis", _run)

    class _IdleAgent:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def run(self, *args, **kwargs):
            return None

    monkeypatch.setattr(openminion, "Agent", _IdleAgent)


def _cli_doc(repo):
    return (repo / "docs" / "cli.md").read_text(encoding="utf-8")


def test_check_no_key_lists_findings_offline(demo, monkeypatch):
    monkeypatch.chdir(demo / "src")
    result = runner.invoke(app, ["check", "v1.0.0"])
    assert result.exit_code == 0, result.output
    assert "README.md:" in result.output
    assert "releaseminion setup" in result.output
    assert (demo / ".releaseminion" / "runs").is_dir()
    assert ".releaseminion/" in (demo / ".git" / "info" / "exclude").read_text(encoding="utf-8")


def test_check_default_base_message(demo):
    result = runner.invoke(app, ["check"])
    assert result.exit_code == 0, result.output
    assert "since v1.1.0" in result.output


def test_check_applies_with_review(demo, monkeypatch):
    _configure()
    _fake_analysis(monkeypatch)
    result = runner.invoke(app, ["check", "v1.0.0"], input="y\n")
    assert result.exit_code == 0, result.output
    assert "--timeout-seconds 5" in _cli_doc(demo)
    assert "Applied 1" in result.output


def test_check_dry_run_writes_nothing(demo, monkeypatch):
    _configure()
    _fake_analysis(monkeypatch)
    before = _cli_doc(demo)
    result = runner.invoke(app, ["check", "v1.0.0", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert _cli_doc(demo) == before
    assert "Apply this fix?" not in result.output


def test_check_head_mismatch_reports_only(demo, monkeypatch):
    _configure()
    _fake_analysis(monkeypatch)
    before = _cli_doc(demo)
    result = runner.invoke(app, ["check", "v1.0.0", "v1.1.0"])
    assert result.exit_code == 0, result.output
    assert _cli_doc(demo) == before
    assert "check it out and re-run" in result.output


def test_check_auth_error_friendly(demo, monkeypatch):
    _configure()

    def _auth(*args, **kwargs):
        raise openminion.ProviderError("invalid api key", code="AUTH_ERROR")

    monkeypatch.setattr(pipeline.agent, "run_analysis", _auth)
    result = runner.invoke(app, ["check", "v1.0.0"])
    assert result.exit_code == 1
    assert "rejected your key" in result.output
    assert "Traceback" not in result.output


def test_check_not_a_repo_friendly(tmp_path, monkeypatch):
    monkeypatch.setenv("RELEASEMINION_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["check"])
    assert result.exit_code == 1
    assert "Not inside a git repository" in result.output
