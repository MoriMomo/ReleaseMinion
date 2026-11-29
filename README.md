# ReleaseMinion

Local-first **Release Readiness and Docs-Drift Assistant** built on the [OpenMinion](https://github.com/openminion/openminion) 0.1 Python SDK for Cortensor Hackathon #5.

**Code changed, docs drifted, here is the fix, approve it.** ReleaseMinion compares two git refs of a Python SDK and finds where the docs are now wrong:
- removed APIs or flags that the docs still mention, with file and line
- new APIs or flags documented nowhere

An OpenMinion agent drafts the fixes as structured edits. A verifier subagent can confirm, downgrade or reject each finding and each edit. Python turns the surviving edits into a unified diff, and nothing is written until you approve each exact diff.

The model never sees raw git diffs, only bounded, structured facts.

## Quick start

```powershell
pipx install git+https://github.com/MoriMomo/ReleaseMinion
releaseminion setup          # once: pick DeepSeek / OpenAI / Groq / other, paste your API key
cd my-project
releaseminion check          # docs problems since your last release tag; approve fixes one by one
```

If you don't have `pipx`, use `pip install git+https://github.com/MoriMomo/ReleaseMinion` inside any virtual environment.

What `check` does:
1. **Finds your repo, last release tag and package automatically.** It reads them from git and `pyproject.toml`, and it works from any subfolder.
2. **Lists every place your docs no longer match your code,** with file and line. This step needs no API key.
3. **Drafts a fix for each problem** with AI and has a second agent verify it.
4. **Shows each fix as a diff.** You answer `y` (apply), `n` (skip), `a` (apply all remaining) or `q` (quit). Nothing is written without your answer.
5. **Prints how to review and undo** (`git diff`, `git checkout -- <files>`).

Useful options:
- `releaseminion check v1.2.0`: compare against a specific tag.
- `--dry-run`: report and save the patch without writing.
- `--no-verify`: skip the verifier, which is faster.

Run details are saved in `.releaseminion/runs/` inside your repo. That folder is hidden from git through `.git/info/exclude`, so your `.gitignore` isn't touched. Your key lives only in `~/.releaseminion/config.env`.

**Try it without a project.** This creates a small demo SDK with deliberately stale docs:
```powershell
python -m releaseminion.demo_repo demo-repo
cd demo-repo
releaseminion check v1.0.0
```

---

# Advanced (hackathon / power users)

The commands below are the building blocks `check` uses. They read `.env` (via `run.bat`) and a repo-local `.openminion-runtime`.

## Architecture

```
collect(base), collect(head)  ─►  compute_drift  ─►  cross_check (code vs head docs: file/line)
                                                          │  + prefetched evidence (source, mentions, anchors)
                                                          ▼
                         Analyst Agent (output_type=AnalysisResult, tool-free)
                         assessments + structured edits + changelog entries
                                                          ▼
                         Verifier subagent() (output_type=VerifierReport, READ_ONLY @tools,
                         one tool-free fallback)  CONFIRMED / DOWNGRADED / REJECTED, ACCEPT / REJECT
                                                          ▼
                         Python merge + exactly-once validation + difflib  ─►  artifacts/<run_id>/
                                                          ▼
  apply --run-id  ─►  Applier Agent + @tool(dangerous=True) apply_doc_edit
                      approval_callback shows the exact diff → you approve/deny → write → read-back
```

| Stage | Model? | Module |
|---|---|---|
| Collect public surface per ref (`__all__`, argparse subcommands/flags, doc refs) | no | `collectors.py` |
| Drift between refs, severity-ordered and capped | no | `delta.py` |
| Code-vs-docs cross-check (`stale_doc_ref`, `undocumented_surface`) | no | `crosscheck.py` |
| Bounded evidence and read-only tools | no | `doc_tools.py` |
| Analyst and verifier | **yes** | `agent.py` |
| Merge, validate, diff | no | `merge.py`, `patcher.py` |
| Approval-gated apply and read-back | **yes**, gated | `applier.py` |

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

### 4. Find docs drift and draft fixes (`analyze`)

```powershell
.\run.bat analyze v0.1.24 dev --repo ..\openminion-dev --verify
```

This writes `artifacts\<run_id>\`:

| File | What it holds |
|---|---|
| `DRIFT_REPORT.md` | Findings with their assessment, the verifier's verdict and the number of edits, plus what was dropped and why |
| `CHANGELOG_DRAFT.md` | A changelog section drafted from the user-facing findings |
| `patch.diff` | Unified diff of the accepted edits, built by Python `difflib` |
| `items.json` / `analysis.json` / `verifier.json` / `merged.json` | Every stage's structured data |
| `telemetry.json` | Each agent run's wall time, SDK stats (`llm_calls`, tokens, tool calls), reply text, and `verifier_mode` (`tools` or `no_tools_fallback`) |
| `bundle.json` | Everything above; this is what `apply` reads |

How each edit is filtered before it reaches you:
- `old_text` must occur exactly once in the file at the head ref.
- The target must be a file the deterministic cross-check named.
- The path must stay inside the repo.
- The verifier must not have rejected the edit or its finding.

Options:
- `--verify` — Run the verifier subagent.
- `--max-findings 10` — Cap findings (`1–50`).
- `--max-model-requests 16` — Cap **agent runs**. Items are analyzed in batches of 4, because OpenMinion caps each decision call at 2,000 output tokens (F-014). The worst case per batch is the analyst plus one JSON repair = 2, or 4 with `--verify` (verifier plus a possible tool-free fallback). So 10 findings with `--verify` can need up to 12. It's checked before any model call. Model calls *inside* a run (the SDK also makes helper calls) are measured in `telemetry.json`, not capped. Tool calls per run are capped by `security.tool_policy.max_calls_per_run` in your OpenMinion `agents.json`; ReleaseMinion's runtime sets 24.
- `--json` — Print the merged result as JSON.

Exit codes: `0` ok · `1` git, provider or budget error · `2` the model output did not match the schema.

### 5. Apply the fixes with approval (`apply`)

`apply` writes into `--repo`, so check out the analyzed head commit (a scratch branch is easiest) and make sure the target files are clean:

```powershell
git -C ..\openminion-dev switch -c rm-demo <head_commit>
.\run.bat apply --run-id <run_id> --repo ..\openminion-dev
```

Each edit's exact diff is shown, and you answer `y` or `n`. There's no auto-approve option.
- The write goes through an `@tool(dangerous=True)` tool gated by OpenMinion's `approval_callback`.
- The tool re-checks the edit against the file on disk, writes it, and reads it back.
- The result table and `apply-ledger.json` record each edit as `applied`, `denied`, `stale: old_text not found`, `readback_failed` or `not attempted`, along with the `mode`:
  - `agent`: the applier agent called the tool.
  - `agent+direct_fallback`: the agent skipped some edits, so the same callback and tool were invoked directly (see FINDINGS F-008).

The exit code is `0` only when every edit ended up `applied` or `denied`. Undo with `git -C ..\openminion-dev checkout -- .`.

### 6. Try the whole loop on the demo repo

OpenMinion's own docs have no stale references between any released tags (see `WHAT_WE_LEARNED.md`), so ReleaseMinion ships a generator for a small **clearly labeled demo SDK** with realistic drift:
- `connect_legacy` was removed, but README and the guide still use it.
- `--timeout` was renamed, but the CLI doc still says `--timeout`.
- `stream_events` was added and is undocumented.

```powershell
.\.venv\Scripts\python.exe -m releaseminion.demo_repo demo-repo
.\run.bat analyze v1.0.0 v1.1.0 --repo demo-repo --package-root src/acme_sdk --verify
.\run.bat apply --run-id <run_id> --repo demo-repo
```

Recorded runs (scrubbed):
- `examples/sample-run-openminion/`: the real OpenMinion `v0.1.24..dev`. The verifier used its tools 32 times and rejected two "removed" exports after finding them moved at head.
- `examples/sample-run-demo-repo/`: five drafted edits, four approved and applied, one denied (`apply-ledger.json`, `applied.diff`).

### Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

81 offline tests. They need no API key and build a tiny two-tag git repo on the fly.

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
- `src/releaseminion/crosscheck.py` — Code-vs-docs cross-check (`stale_doc_ref`, `undocumented_surface`) with file/line hits.
- `src/releaseminion/schemas.py` — Typed contracts (`AnalysisItem`, `AnalysisResult`, `VerifierReport`, `DocEdit`).
- `src/releaseminion/doc_tools.py` — Bounded evidence prefetch and `READ_ONLY` `@tool`s over git refs.
- `src/releaseminion/agent.py` — `verdict` agent; `run_analysis` analyst `Agent` + verifier `subagent()`.
- `src/releaseminion/merge.py` / `patcher.py` — Verifier merge rules; exactly-once edit validation and `difflib` diff.
- `src/releaseminion/applier.py` — `@tool(dangerous=True)` + `approval_callback` apply with disk read-back.
- `src/releaseminion/artifacts.py` / `scrub.py` — Run folders; scrubbing runs before publishing.
- `src/releaseminion/cli.py` — Typer CLI (`collect`, `drift`, `verdict`, `analyze`, `apply`).
- `tests/` — Offline pytest suite (no API key; builds a tiny two-tag git repo).
- `bug_reports/` — Upstream issue drafts for findings F-001…F-008.
- `scripts/bug_probes/` — Offline OpenMinion `0.1.24-dev` repro scripts.
- `FINDINGS_LOG.md` — Timestamped engineering log of SDK behavior, DeepSeek tests, and bug findings.
