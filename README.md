# ReleaseMinion

Local-first **Release Readiness and Docs-Drift Assistant** built on the [OpenMinion](https://github.com/openminion/openminion) 0.1 Python SDK for Cortensor Hackathon #5.

Instead of feeding large raw git diffs to an LLM, ReleaseMinion runs deterministic static collectors against two git refs (public `__all__` exports, CLI subcommands/flags, and Markdown doc symbol references), computes an ordered, capped drift report, and passes only those structured facts to an OpenMinion `Agent` for a schema-validated readiness verdict (`go`, `caution`, or `no-go`) with an optional verifier `subagent()`.

---

## Setup

### 1. Create an isolated virtual environment

```powershell
cd releaseminion
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

### 2. Configure environment variables (only needed for `verdict`)

Copy `.env.example` to `.env` and add your API key (never commit `.env`):

```powershell
Copy-Item .env.example .env
```

`.env` fields:
- `DEEPSEEK_API_KEY=` — API key for the default `releaseminion` profile (`deepseek-flash` via OpenAI-compatible endpoint).
- `CORTENSOR_API_KEY=` — Optional key for the `releaseminion-cortensor` profile (`cortensor-portal` / `oss-20b`).
- `OPENMINION_HOME=./.openminion-runtime` — Keeps OpenMinion config/state isolated inside this folder.
- `OPENMINION_DATA_ROOT=./.openminion-runtime/.openminion`

Load `.env` into your current PowerShell session before running `verdict` or `openminion` CLI commands:

```powershell
Get-Content .env | ForEach-Object {
  $line = $_.Trim()
  if ($line -and -not $line.StartsWith('#') -and $line.Contains('=')) {
    $k, $v = $line.Split('=', 2)
    [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), 'Process')
  }
}
```

If you have not initialized `.openminion-runtime` yet, configure a provider profile with OpenMinion:

```powershell
New-Item -ItemType Directory -Force -Path $env:OPENMINION_HOME | Out-Null
openminion setup --provider deepseek --agent releaseminion --model deepseek-flash --no-chat --check-provider
```

---

## How to Use ReleaseMinion

All `collect` and `drift` commands run **100% offline** with no API key required.

### Quick start (`run.bat`)

`run.bat` loads `.env` (plain `KEY=value` lines, no spaces around `=`) and runs the venv's `releaseminion.exe`. With no arguments it runs the default demo `drift v0.1.20 dev --repo ..\openminion-dev`. Any arguments are passed straight through:

```powershell
.\run.bat
.\run.bat verdict v0.1.20 dev --repo ..\openminion-dev --verify
```

### 1. Diff two git refs (`drift`)

Compare two tags, branches, or commit SHAs in a target repository (for example, `..\openminion-dev`):

```powershell
.\.venv\Scripts\releaseminion.exe drift v0.1.20 dev --repo ..\openminion-dev
```

Useful options:
- `--max-findings 15` — Cap output findings (`1–50`, default `10`, prioritized by removals and surface severity).
- `--json` — Emit machine-readable JSON instead of a Rich table.
- `--package-root src/openminion` — Python package subtree to scan.
- `--docs-root docs` — Markdown docs subtree to scan for symbol references.

### 2. Snapshot a single ref (`collect`)

Extract `public_exports`, `cli_subcommands`, `cli_flags`, and `doc_symbol_refs` for one git ref:

```powershell
.\.venv\Scripts\releaseminion.exe collect dev --repo ..\openminion-dev --out facts-dev.json
```

### 3. Run the AI readiness verdict (`verdict`)

Load `.env` first (see Setup step 2), then run:

```powershell
.\.venv\Scripts\releaseminion.exe verdict v0.1.20 dev --repo ..\openminion-dev
```

Run with the bounded verifier `subagent()` cross-check:

```powershell
.\.venv\Scripts\releaseminion.exe verdict v0.1.20 dev --repo ..\openminion-dev --verify
```

Useful options:
- `--agent releaseminion` — Configured OpenMinion profile ID to use (default: `releaseminion`).
- `--max-findings 10` — Cap findings sent to the model.
- `--max-model-requests 8` — Cap agent runs (`1–30`; `--verify` needs 2). Checked before any model call.
- `--json` — Print the Pydantic `ReadinessVerdict` as JSON.

Exit codes for `verdict`:
- `0` — Valid schema verdict returned.
- `1` — Git error or `ProviderError` (transport/auth/rate-limit failure).
- `2` — `AgentOutputValidationError` (model output did not satisfy `ReadinessVerdict` schema).

---

## Running the OpenMinion Bug Probes (Offline)

The `scripts/bug_probes/` scripts test OpenMinion's `dev` branch directly using the separate `..\openminion-dev\.venv` environment (no API keys required):

```powershell
cd ..
.\openminion-dev\.venv\Scripts\python.exe .\releaseminion\scripts\bug_probes\probe_clis.py
.\openminion-dev\.venv\Scripts\python.exe .\releaseminion\scripts\bug_probes\stub_cortensor_gateway.py
.\openminion-dev\.venv\Scripts\python.exe .\releaseminion\scripts\bug_probes\probe_subagent_parity.py
```

---

## Project Structure

- `src/releaseminion/config.py` — `CollectorScopeConfig` and `ReleaseMinionConfig` guardrails (`collect_raw_git_diffs=False`, `max_findings`, `max_model_requests` — enforced in `agent.py` as a cap on agent runs, since the SDK `Agent` has no per-run request limit).
- `src/releaseminion/collectors.py` — Two-pass `git cat-file --batch` + static `ast` collectors (`RefFacts`).
- `src/releaseminion/delta.py` — Severity-ordered drift diffing (`compute_drift`, `DriftReport`).
- `src/releaseminion/agent.py` — OpenMinion `Agent` (`output_type=ReadinessVerdict`) and bounded `subagent()` verifier.
- `src/releaseminion/cli.py` — Typer CLI (`collect`, `drift`, `verdict`).
- `scripts/bug_probes/` — Offline OpenMinion `0.1.24-dev` repro scripts.
- `FINDINGS_LOG.md` — Timestamped engineering log of SDK behavior, DeepSeek tests, and bug findings.
