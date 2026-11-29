# ReleaseMinion — One-Command CLI (Design)

Date: 2026-11-29 · Owner decision: approach **A** (one-command local CLI); GitHub bot deferred.

## 1. Intent

Real developers should be able to install ReleaseMinion once and then, inside any
Python repo, run a single command that finds docs drift since their last release
and lets them accept fixes one by one, without knowing about run ids, package
roots, OpenMinion profiles, `.env` files or checkout steps.

Target experience:
```
pipx install git+https://github.com/MoriMomo/ReleaseMinion
releaseminion setup          # once per machine
cd my-project
releaseminion check          # last tag → HEAD; review & apply fixes inline
```

## 2. Current friction (what this removes)

| Today | After |
|---|---|
| clone, create a venv, `pip install -e .` | `pipx install git+…` (puts `releaseminion` on PATH) |
| copy `.env`, paste the key, set two `OPENMINION_*` folders, run `openminion setup` | `releaseminion setup` asks 2–3 questions |
| `run.bat` needed to load `.env` | the CLI loads its own user config at startup |
| `analyze v1.0.0 v1.1.0 --repo … --package-root src/x --verify` | `check`, with everything auto-detected and verify on |
| copy the run id, then `apply --run-id …` | review/apply happens in the same run |
| check out the analyzed commit before applying | the analysis targets `HEAD`; applying edits the working copy |

## 3. Goals

1. **`releaseminion setup`** (interactive, re-runnable):
   - Provider choice: **DeepSeek** (default), OpenAI, Groq, or "other OpenAI-compatible" (asks for a base URL).
   - Model, with a preset default per provider.
   - API key, typed with hidden input.
   - Writes a per-user config folder (`~/.releaseminion/`, or `%USERPROFILE%\.releaseminion\`):
     - `config.env`: the key and settings. Owner-only permissions where the OS supports them.
     - `openminion/`: a private OpenMinion home with an `agents.json` profile `releaseminion`. That file has `default_agent: releaseminion`, `api_key_env` pointing at the key variable, and tool caps of 24 per run and 12 per tool.
   - Optionally makes one tiny validation call (`--check-provider`), and reports success or the provider error in plain words.
   - Re-running shows the current settings and lets the user change them.
2. **`releaseminion check [BASE] [HEAD]`**, run inside a git repo:
   - **Repo:** the current directory's git top level. `--repo` overrides it.
   - **BASE:** the newest tag reachable from `HEAD` (`git describe --tags --abbrev=0`). With no tags, the command explains and asks for `BASE`.
   - **HEAD:** defaults to `HEAD`.
   - **Package root:** auto-detected from `pyproject.toml` (setuptools `packages.find.where` plus the project name, the `src/<name>` layout, or `<name>/`). If that's ambiguous, it lists the candidates and asks; `--package-root` overrides.
   - **Docs root:** `docs/` if present. The root README and CHANGELOG are always scanned.
   - **Verify** is on by default; `--no-verify` turns it off.
   - **Output:** a short plain-language summary first ("4 docs problems found since v1.0.0"), then the findings table.
   - **Review:** each surviving fix is shown as a diff and asked `[y]es / [n]o / [a]ll remaining / [q]uit`. Approved edits are applied through the existing approval-gated apply path (applier agent + `@tool(dangerous=True)` + read-back, with the direct fallback), and the results are listed. It ends with one line: "Applied 3, skipped 1. Review with `git diff`. Undo with `git checkout -- <files>`."
   - **Artifacts:** still written to `.releaseminion/runs/<run_id>/` inside the target repo. That path goes into the repo's `.git/info/exclude`, not its `.gitignore`, so the user's repo files aren't touched.
   - `--dry-run` reports and saves the patch but never prompts or writes.
   - `--yes` is **not** offered. Every write needs an explicit `y` or `a` at the prompt; `a` approves the rest of *this* run after the user has seen the first diff.
3. **Works without an API key.** If no provider is configured, `check` still runs the deterministic drift and code-vs-docs check and prints findings with locations. It ends with "Run `releaseminion setup` to get AI-drafted fixes." It exits 0.
4. **Friendly errors.** These are short messages with a next step, never a traceback:
   - not a git repo
   - no tags
   - package not found
   - provider auth or rate-limit error
   - timeout
   - working tree dirty in the target files
   - budget exceeded

   `--debug` shows tracebacks.
5. **Install path:** `pipx install git+https://github.com/MoriMomo/ReleaseMinion` works on Windows, macOS and Linux. The README "Quick start" becomes those 3 commands. The current detailed sections move to "Advanced".

## 4. Non-goals
- GitHub Action or PR bot (that's approach B; deferred).
- Publishing to PyPI (an outward action; possible later).
- Non-Python projects; changing the detection surfaces (exports, argparse CLI, docs).
- Removing the existing commands. `collect`, `drift`, `verdict`, `analyze` and `apply` stay for advanced use and the hackathon story; `check` composes them.

## 5. Anti-goals
- Any write without the user seeing that edit's diff first. `a` (all remaining) counts only after at least one diff has been shown in this run.
- Storing the API key inside the repo, inside `agents.json`, or in artifacts. The key lives only in the user config `config.env`, loaded into the process environment.
- Modifying the user's tracked files other than through approved edits (no `.gitignore` edits).
- Making the existing offline tests depend on a key or the network.

## 6. Constraints
- `openminion==0.1.24` behavior learned live stays respected:
  - fresh session per agent run
  - batches of 4
  - salvage
  - explicit timeouts (analysis runs 300 s; apply runs 1800 s)
  - tool-free analyst
- The analysis targets `HEAD` (git objects), and applying edits the working copy. So **before** prompting, `check` must confirm that the target files are unmodified relative to `HEAD`. If they're modified, it skips those edits with a clear reason rather than aborting the whole run.
- Python 3.11+, Windows first-class (CRLF, `%USERPROFILE%`).
- The config folder can be overridden with the `RELEASEMINION_HOME` environment variable, for tests and power users.

## 6b. Calls settled after builder review (*builder's calls*)
1. **Config precedence.** `setup` and `check` always use the user config:
   - At startup they set `OPENMINION_HOME` and `OPENMINION_DATA_ROOT` to `~/.releaseminion/openminion` and load the key variable from `config.env`, overriding the shell for this process only.
   - "AI configured" means `config.env` has a non-empty key, not that some variable happens to be in the environment.
   - The old commands (`analyze`, `verdict`, `apply`, `run.bat`) are unchanged and keep using `.env` and the repo-local `.openminion-runtime`, so the hackathon flow and the Cortensor profile keep working.
   - This also stops OpenMinion from creating `.openminion/` inside the user's repo.
2. **Default BASE** is the newest tag reachable from `HEAD` that does **not** point at `HEAD` itself. Run before tagging, that's "drift since the last release". Run right after tagging, it's the previous release. The summary names the tag used.
3. **An explicit HEAD that isn't the checked-out commit** (for example `check v1.0.0 v1.1.0` while on `main`) means **report only**:
   - It writes findings and the patch with no prompts or writes, and prints how to apply (check out that commit and re-run).
   - Writing is allowed only when the analyzed commit equals the checked-out `HEAD`.
   - Target files modified relative to `HEAD` are skipped one by one with a reason, instead of aborting the run.
   - `applier.check_preconditions` is reworked for `check`. The old `apply` command keeps its current strict behavior.

## 7. Approaches (decided)

| | Approach | Trade-off |
|---|---|---|
| **A (picked)** | One-command local CLI (`setup` + `check`) | Smallest step to real usability; the developer must remember to run it |
| B | GitHub PR bot with suggested changes | Zero effort for the developer, but needs a CI secret, the OpenMinion runtime in CI and GitHub API work; deferred |
| C | A, then B as a thin `--ci` wrapper | Recommended long term; only A is in scope now |

## 8. Left to the builder
- Module layout (for example `setup_cmd.py`, `check_cmd.py`, `userconfig.py`, `detect.py`).
- Exact prompt wording and colors.
- How the OpenMinion profile is generated: a template written by ReleaseMinion, or `openminion config init` plus a patch. It must produce the profile described in Goal 1.
- How the per-edit y/n/a/q answers are fed to the existing approval callback.
