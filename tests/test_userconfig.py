import os

import pytest

from releaseminion.userconfig import (
    PRESETS,
    UserConfig,
    activate,
    is_ai_configured,
    load_user_config,
    release_home,
    save_user_config,
)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RELEASEMINION_HOME", str(tmp_path))
    return tmp_path


def _cfg(key="sk-test"):
    p = PRESETS["deepseek"]
    return UserConfig(provider="deepseek", base_url=p.base_url, model=p.model,
                      key_env=p.key_env, api_key=key)


def test_release_home_env_override(home):
    assert release_home() == home


def test_save_load_roundtrip(home):
    path = save_user_config(_cfg())
    assert load_user_config() == _cfg()
    assert "DEEPSEEK_API_KEY=sk-test" in path.read_text(encoding="utf-8")


def test_load_missing_returns_none(home):
    assert load_user_config() is None


def test_is_ai_configured_requires_key():
    assert is_ai_configured(_cfg()) is True
    assert is_ai_configured(_cfg(key="")) is False
    assert is_ai_configured(None) is False


def test_activate_overrides_shell_env(home, monkeypatch):
    monkeypatch.setenv("OPENMINION_HOME", "/elsewhere")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    activate(_cfg())
    assert os.environ["OPENMINION_HOME"] == str(home / "openminion")
    assert os.environ["OPENMINION_DATA_ROOT"] == str(home / "openminion" / ".openminion")
    assert os.environ["DEEPSEEK_API_KEY"] == "sk-test"


def test_presets():
    assert PRESETS["deepseek"].base_url == "https://api.deepseek.com/v1"
    assert PRESETS["groq"].key_env == "GROQ_API_KEY"
    assert PRESETS["other"].key_env == "RELEASEMINION_API_KEY"
