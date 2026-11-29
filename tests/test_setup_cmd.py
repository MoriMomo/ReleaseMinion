import json

import openminion
import pytest
from typer.testing import CliRunner

from releaseminion.cli import app
from releaseminion.setup_cmd import write_openminion_profile
from releaseminion.userconfig import PRESETS, UserConfig, load_user_config

runner = CliRunner()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RELEASEMINION_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def test_write_openminion_profile_patches_agents_json(home):
    p = PRESETS["deepseek"]
    cfg = UserConfig(provider="deepseek", base_url=p.base_url, model=p.model,
                     key_env=p.key_env, api_key="sk-secret-value")
    path = write_openminion_profile(cfg, home)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["default_agent"] == "releaseminion"
    assert data["agents"]["releaseminion"]["provider"] == "openai"
    assert "openminion" not in data["agents"]
    provider = data["providers"]["openai"]
    assert provider["api_key_env"] == "DEEPSEEK_API_KEY"
    assert provider["base_url"] == "https://api.deepseek.com/v1"
    assert provider["model"] == "deepseek-flash"
    assert data["security"]["tool_policy"]["max_calls_per_run"] == 24
    assert data["security"]["tool_policy"]["max_calls_per_tool"] == 12
    assert "sk-secret-value" not in path.read_text(encoding="utf-8")


def test_setup_prompts_and_saves(home):
    result = runner.invoke(app, ["setup", "--no-check"], input="deepseek\n\nsk-test\n")
    assert result.exit_code == 0, result.output
    assert load_user_config().api_key == "sk-test"
    assert "releaseminion check" in result.output
    assert (home / "openminion" / ".openminion" / "agents.json").exists()


def test_setup_rerun_keeps_existing_key(home):
    runner.invoke(app, ["setup", "--no-check"], input="deepseek\n\nsk-first\n")
    result = runner.invoke(app, ["setup", "--no-check"], input="deepseek\n\n\n")
    assert result.exit_code == 0, result.output
    assert load_user_config().api_key == "sk-first"


def test_setup_check_failure_is_friendly(home, monkeypatch):
    class _Failing:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def run(self, *args, **kwargs):
            raise openminion.ProviderError("bad key", code="AUTH_ERROR")

    monkeypatch.setattr(openminion, "Agent", _Failing)
    result = runner.invoke(app, ["setup", "--check"], input="deepseek\n\nsk-bad\n")
    assert result.exit_code == 1
    assert "Provider check failed" in result.output
    assert "Traceback" not in result.output


def test_setup_profile_failure_does_not_save_key(home, monkeypatch):
    """Review Important 1: a failed setup must not leave a half-configured state."""
    from releaseminion import setup_cmd

    def _fail(cfg, home):
        raise RuntimeError("OpenMinion config init failed: boom")

    monkeypatch.setattr(setup_cmd, "write_openminion_profile", _fail)
    result = runner.invoke(app, ["setup", "--no-check"], input="deepseek\n\nsk-test\n")
    assert result.exit_code == 1 and "Setup failed" in result.output
    assert load_user_config() is None
