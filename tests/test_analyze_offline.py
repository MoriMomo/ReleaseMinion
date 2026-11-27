from typer.testing import CliRunner

from releaseminion import agent as agent_module
from releaseminion.cli import app

runner = CliRunner()


def test_analyze_no_findings_no_model_call(tiny_repo, tmp_path, monkeypatch):
    def _boom(*args, **kwargs):
        raise AssertionError("run_analysis must not be called with no findings")

    monkeypatch.setattr(agent_module, "run_analysis", _boom)
    out = tmp_path / "artifacts"
    result = runner.invoke(app, [
        "analyze", "v1", "v1", "--repo", str(tiny_repo),
        "--package-root", "src/pkg", "--out", str(out),
    ])
    assert result.exit_code == 0, result.output
    (run_dir,) = list(out.iterdir())
    assert "No drift" in (run_dir / "DRIFT_REPORT.md").read_text(encoding="utf-8")


def test_analyze_budget_exceeded(tiny_repo, tmp_path):
    result = runner.invoke(app, [
        "analyze", "v1", "v2", "--repo", str(tiny_repo), "--package-root", "src/pkg",
        "--verify", "--max-model-requests", "1", "--out", str(tmp_path / "a"),
    ])
    assert result.exit_code == 1
    assert "budget exceeded" in result.output


def test_analyze_turn_timeout_exits_cleanly(tiny_repo, tmp_path, monkeypatch):
    import openminion

    def _timeout(*args, **kwargs):
        raise openminion.TurnTimeoutError("Turn execution timed out after 90.00 seconds.")

    monkeypatch.setattr(agent_module, "run_analysis", _timeout)
    result = runner.invoke(app, [
        "analyze", "v1", "v2", "--repo", str(tiny_repo), "--package-root", "src/pkg",
        "--out", str(tmp_path / "a"),
    ])
    assert result.exit_code == 1
    assert "timed out" in result.output
