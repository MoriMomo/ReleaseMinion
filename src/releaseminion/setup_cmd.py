"""``releaseminion setup``: one-time, re-runnable provider + key configuration."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import typer
from rich.console import Console

from .userconfig import (
    PRESETS,
    UserConfig,
    activate,
    load_user_config,
    release_home,
    save_user_config,
)

_console = Console()


def write_openminion_profile(cfg: UserConfig, home: Path) -> Path:
    """Create a private OpenMinion home with a ``releaseminion`` profile; return agents.json."""
    om_home = home / "openminion"
    env = {**os.environ, "OPENMINION_HOME": str(om_home),
           "OPENMINION_DATA_ROOT": str(om_home / ".openminion"), "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, "-m", "openminion", "config", "init", "--provider", "openai", "--force"],
        env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    path = om_home / ".openminion" / "agents.json"
    if proc.returncode != 0 or not path.exists():
        raise RuntimeError(f"OpenMinion config init failed: {proc.stderr.strip()[-500:]}")

    data = json.loads(path.read_text(encoding="utf-8"))
    agents = data.get("agents", {})
    profile = agents.pop("openminion", None) or {"default_channel": "console", "role": ""}
    profile.update({"name": "releaseminion", "provider": "openai",
                    "role": "Release readiness and docs-drift analysis agent."})
    data["agents"] = {"releaseminion": profile}
    data["default_agent"] = "releaseminion"
    provider = data.setdefault("providers", {}).setdefault("openai", {})
    provider.update({"base_url": cfg.base_url, "model": cfg.model,
                     "api_key_env": cfg.key_env, "max_tokens": 4096, "api_key": ""})
    policy = data.setdefault("security", {}).setdefault("tool_policy", {})
    policy.update({"max_calls_per_run": 24, "max_calls_per_tool": 12})
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def _check_connection(cfg: UserConfig) -> tuple[bool, str]:
    activate(cfg)
    import openminion

    try:
        with openminion.Agent(agent_id="releaseminion") as agent:
            agent.run("Reply with OK", timeout_seconds=60)
    except openminion.ProviderError as exc:
        return False, f"{exc.code}: {exc.message}"
    except Exception as exc:  # noqa: BLE001 - shown to the user, never a traceback
        return False, f"{type(exc).__name__}: {exc}"
    return True, "OK"


def setup_cmd(
    provider: str = typer.Option(None, "--provider", help="deepseek, openai, groq or other."),
    model: str = typer.Option(None, "--model", help="Model id (defaults to the provider's)."),
    check: bool = typer.Option(True, "--check/--no-check", help="Test the connection after saving."),
) -> None:
    """Configure the AI provider and API key once (re-run any time to change them)."""
    home = release_home()
    current = load_user_config(home)
    if current:
        _console.print(f"Current: [bold]{current.provider}[/bold] · {current.model} · {current.base_url}")

    choices = ", ".join(PRESETS)
    while provider not in PRESETS:
        if provider:
            _console.print(f"Unknown provider {provider!r}; choose one of: {choices}")
        provider = typer.prompt(
            f"AI provider ({choices})", default=(current.provider if current else "deepseek")
        ).strip().lower()
    preset = PRESETS[provider]
    base_url = preset.base_url
    if provider == "other":
        base_url = typer.prompt("Base URL (OpenAI-compatible, e.g. https://host/v1)")
    keep = current if current and current.provider == provider else None
    model = model or typer.prompt("Model", default=(keep.model if keep else preset.model) or None)

    api_key = ""
    while not api_key:
        hint = " (Enter to keep the current one)" if keep and keep.api_key else ""
        api_key = typer.prompt(f"{preset.name} API key{hint}", default="", hide_input=True,
                               show_default=False).strip()
        if not api_key and keep and keep.api_key:
            api_key = keep.api_key

    cfg = UserConfig(provider=provider, base_url=base_url, model=model,
                     key_env=preset.key_env, api_key=api_key)
    try:
        write_openminion_profile(cfg, home)  # first: never save a key without a profile
    except Exception as exc:
        _console.print("[red]Setup failed:[/red] ", end="")
        _console.print(str(exc), markup=False)
        raise typer.Exit(code=1) from exc
    path = save_user_config(cfg, home)
    _console.print(f"Saved {path}")

    if check:
        ok, detail = _check_connection(cfg)
        if not ok:
            _console.print(f"[red]Provider check failed[/red] — {detail}")
            _console.print("Check the key and model, then run `releaseminion setup` again.")
            raise typer.Exit(code=1)
        _console.print("[green]Connection OK[/green]")
    _console.print("Done. Now run `releaseminion check` inside your project.")
