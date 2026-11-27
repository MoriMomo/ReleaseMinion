"""Probe 1: Under-probed sibling operator CLIs and Phase 1 CLI leads on latest dev."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS_DIR = Path(sys.executable).resolve().parent
OPENMINION_DEV_ROOT = Path(__file__).resolve().parents[3] / "openminion-dev"

PRIORITY_CLIS = ["skillctl", "retrievectl", "a2actl", "openminiond"]
SECONDARY_CLIS = [
    "sessctl",
    "rlmctl",
    "telemetryctl",
    "opsctl",
    "artifactctl",
    "brainctl",
    "policyctl",
    "memctl",
    "agentregctl",
    "contextctl",
    "identityctl",
    "runtimectl",
]


def _run(
    cmd: list[str],
    *,
    env: dict[str, str],
    cwd: Path,
    timeout: int = 15,
) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return -9, "", f"TIMEOUT after {timeout}s"


def _cli_exe(name: str) -> str:
    exe = SCRIPTS_DIR / f"{name}.exe"
    if exe.exists():
        return str(exe)
    return name


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="om_probe_clis_", ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        home_dir = tmp_path / "home"
        data_dir = home_dir / ".openminion"
        home_dir.mkdir(parents=True, exist_ok=True)
        cfg_path = tmp_path / "config.json"

        env = os.environ.copy()
        env["OPENMINION_HOME"] = str(home_dir)
        env["OPENMINION_DATA_ROOT"] = str(data_dir)
        env["PYTHONIOENCODING"] = "utf-8"

        py = sys.executable

        print("=== STEP 1: Init echo config (global --config before subcommand) ===")
        rc, out, err = _run(
            [py, "-m", "openminion", "--config", str(cfg_path), "config", "init", "--provider", "echo", "--force"],
            env=env,
            cwd=tmp_path,
            timeout=30,
        )
        print(f"config init rc={rc}\nSTDOUT: {out[:400]}\nSTDERR: {err[:400]}")

        print("\n=== STEP 2: Re-verify Phase 1 leads on latest dev ===")
        phase1_cmds = [
            ("verify_smoke", [py, "-m", "openminion", "--config", str(cfg_path), "verify", "smoke"]),
            ("doctor_json", [py, "-m", "openminion", "--config", str(cfg_path), "doctor", "--json"]),
            ("doctor_check_turn_json", [py, "-m", "openminion", "--config", str(cfg_path), "doctor", "--check-turn", "--json"]),
            ("agent_message_hello", [py, "-m", "openminion", "--config", str(cfg_path), "agent", "--message", "hello"]),
            ("agent_status_default", [py, "-m", "openminion", "--config", str(cfg_path), "agent", "status", "--agent-id", "default"]),
            ("provider_switching_default", [py, str(OPENMINION_DEV_ROOT / "examples" / "sdk" / "provider_switching.py"), "--config", str(cfg_path), "--agent", "default"]),
        ]
        for label, cmd in phase1_cmds:
            rc, out, err = _run(cmd, env=env, cwd=tmp_path, timeout=35)
            summary = out
            if label in {"doctor_json", "doctor_check_turn_json"} and out:
                try:
                    data = json.loads(out)
                    summary = json.dumps(data.get("summary", {}), ensure_ascii=False)
                except json.JSONDecodeError:
                    summary = out[-400:]
            print(f"[{label}] rc={rc}")
            if summary:
                print(f"  OUT: {summary[-500:]}")
            if err:
                err_lines = [ln for ln in err.splitlines() if "INFO openminion.modules.tool.bootstrap:" not in ln]
                if err_lines:
                    print("  ERR: " + "\n  ".join(err_lines[-10:]))

        print("\n=== STEP 3: Probe priority & secondary sibling CLIs ===")
        probe_specs: dict[str, list[list[str]]] = {
            "skillctl": [
                ["--help"],
                ["list"],
                ["list", "--json"],
                ["--config", str(tmp_path / "missing.json"), "list"],
                ["list", "--config", str(tmp_path / "missing.json")],
            ],
            "retrievectl": [
                ["--help"],
                ["status"],
                ["--config", str(tmp_path / "missing.json"), "status"],
                ["status", "--config", str(tmp_path / "missing.json")],
            ],
            "a2actl": [
                ["--help"],
                ["status"],
                ["list"],
                ["--config", str(tmp_path / "missing.json"), "status"],
            ],
            "openminiond": [
                ["--help"],
                ["status"],
            ],
        }
        for cli in SECONDARY_CLIS:
            probe_specs[cli] = [
                ["--help"],
                ["status"],
                ["list"],
                ["--config", str(tmp_path / "missing.json"), "status"],
            ]

        for cli_name in PRIORITY_CLIS + SECONDARY_CLIS:
            exe = _cli_exe(cli_name)
            print(f"\n--- {cli_name} ({exe}) ---")
            for argv in probe_specs[cli_name]:
                rc, out, err = _run([exe, *argv], env=env, cwd=tmp_path, timeout=15)
                has_tb = "Traceback (most recent call last):" in (out + "\n" + err)
                first_out = out.splitlines()[0] if out else ""
                last_err = " | ".join(err.splitlines()[-4:]) if err else ""
                flag_tag = " [TRACEBACK!]" if has_tb else ""
                print(f"  args={argv} -> rc={rc}{flag_tag}")
                if first_out and argv != ["--help"]:
                    print(f"    out: {first_out[:240]}")
                if last_err and (rc != 0 or has_tb):
                    print(f"    err: {last_err[:320]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
