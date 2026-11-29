"""Per-user configuration for ``releaseminion setup`` / ``check``.

Lives in ``~/.releaseminion/`` (``RELEASEMINION_HOME`` overrides):

* ``config.env``  -- provider settings and the API key (owner-only where supported)
* ``openminion/`` -- a private OpenMinion home with the ``releaseminion`` profile

The old commands (``analyze``, ``verdict``, ``apply``, ``run.bat``) do not use this.
"""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel


class Preset(BaseModel):
    name: str
    base_url: str
    model: str
    key_env: str


PRESETS: dict[str, Preset] = {
    "deepseek": Preset(name="DeepSeek", base_url="https://api.deepseek.com/v1",
                       model="deepseek-flash", key_env="DEEPSEEK_API_KEY"),
    "openai": Preset(name="OpenAI", base_url="https://api.openai.com/v1",
                     model="gpt-4.1-mini", key_env="OPENAI_API_KEY"),
    "groq": Preset(name="Groq", base_url="https://api.groq.com/openai/v1",
                   model="openai/gpt-oss-20b", key_env="GROQ_API_KEY"),
    "other": Preset(name="Other OpenAI-compatible", base_url="", model="",
                    key_env="RELEASEMINION_API_KEY"),
}


class UserConfig(BaseModel):
    provider: str
    base_url: str
    model: str
    key_env: str
    api_key: str


def release_home() -> Path:
    override = os.environ.get("RELEASEMINION_HOME")
    return Path(override) if override else Path.home() / ".releaseminion"


def _config_path(home: Path | None) -> Path:
    return (home or release_home()) / "config.env"


def load_user_config(home: Path | None = None) -> UserConfig | None:
    path = _config_path(home)
    if not path.exists():
        return None
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#"):
            values[key.strip()] = value.strip()
    key_env = values.get("RELEASEMINION_KEY_ENV", "")
    return UserConfig(
        provider=values.get("RELEASEMINION_PROVIDER", ""),
        base_url=values.get("RELEASEMINION_BASE_URL", ""),
        model=values.get("RELEASEMINION_MODEL", ""),
        key_env=key_env,
        api_key=values.get(key_env, "") if key_env else "",
    )


def save_user_config(cfg: UserConfig, home: Path | None = None) -> Path:
    path = _config_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# ReleaseMinion user config (written by `releaseminion setup`). Keep private.\n"
        f"RELEASEMINION_PROVIDER={cfg.provider}\n"
        f"RELEASEMINION_BASE_URL={cfg.base_url}\n"
        f"RELEASEMINION_MODEL={cfg.model}\n"
        f"RELEASEMINION_KEY_ENV={cfg.key_env}\n"
        f"{cfg.key_env}={cfg.api_key}\n",
        encoding="utf-8",
    )
    if os.name != "nt":
        os.chmod(path, 0o600)
    return path


def is_ai_configured(cfg: UserConfig | None) -> bool:
    return bool(cfg and cfg.api_key and cfg.key_env)


def activate(cfg: UserConfig | None, home: Path | None = None) -> None:
    """Point OpenMinion at the private home; export the key (this process only)."""
    root = (home or release_home()) / "openminion"
    os.environ["OPENMINION_HOME"] = str(root)
    os.environ["OPENMINION_DATA_ROOT"] = str(root / ".openminion")
    if is_ai_configured(cfg):
        os.environ[cfg.key_env] = cfg.api_key
