"""Make a run folder safe to publish: home path -> ``~``, keys and secrets removed.

Usage: ``python -m releaseminion.scrub <run_dir> <out_dir>`` (reads secret values
from ``.env`` in the current folder when present).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_KEY = re.compile(r"sk-[A-Za-z0-9]{10,}")


def _home_variants(home: str) -> list[str]:
    win = home.replace("/", "\\")
    return sorted({win, win.replace("\\", "\\\\"), win.replace("\\", "/")}, key=len, reverse=True)


def scrub(run_dir: Path, out_dir: Path, *, home: str, secrets: list[str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for path in sorted(run_dir.iterdir()):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for variant in _home_variants(home):
            text = re.sub(re.escape(variant), "~", text, flags=re.IGNORECASE)
        text = _KEY.sub("[REDACTED_KEY]", text)
        for secret in secrets:
            if len(secret) >= 4:
                text = text.replace(secret, "[REDACTED]")
        (out_dir / path.name).write_text(text, encoding="utf-8", newline="")


def _env_secrets(env_file: Path) -> list[str]:
    if not env_file.exists():
        return []
    values = []
    for line in env_file.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#") and "KEY" in key.upper():
            values.append(value.strip())
    return values


if __name__ == "__main__":
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    scrub(src, dst, home=str(Path.home()), secrets=_env_secrets(Path(".env")))
    print(f"scrubbed {src} -> {dst}")
