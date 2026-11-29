# ReleaseMinion One-Command CLI — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A developer installs ReleaseMinion once, runs `releaseminion setup` once, and then runs `releaseminion check` inside any Python repo to see docs drift since the last release and accept fixes one by one.

**Architecture:**
- **New modules:** a per-user config module (`userconfig.py`), repo auto-detection (`detect.py`), a reusable pipeline extracted from today's `analyze` command (`pipeline.py`), and two new commands (`setup`, `check`).
- **Reuse:** `check` reuses the existing analyst, verifier, merge, patch and approval-gated apply code. It only adds an inline review prompt and a per-edit dirty-file skip.
- **Unchanged:** the old commands and `run.bat` behave exactly as now.

**Tech Stack:** Python 3.11, typer, rich, pydantic v2, `openminion==0.1.24`, git CLI, pytest.

**Spec:** `docs/superpowers/specs/2026-11-29-one-command-cli-design.md`

## Global Constraints

- **Config location:** `~/.releaseminion/` (Windows: `%USERPROFILE%\.releaseminion\`), overridable with the `RELEASEMINION_HOME` environment variable.
  - The key lives only in `<home>/config.env`.
  - The OpenMinion home is `<home>/openminion`, with `OPENMINION_DATA_ROOT=<home>/openminion/.openminion`.
- **Environment precedence:** `setup` and `check` set `OPENMINION_HOME`, `OPENMINION_DATA_ROOT` and the key variable from the user config, overriding the shell for this process only.
  - "AI configured" means `config.env` has a non-empty key.
  - `collect`, `drift`, `verdict`, `analyze`, `apply` and `run.bat` are unchanged.
- **Default BASE:** the newest tag reachable from `HEAD` that does not point at `HEAD`. Default HEAD is `HEAD`.
- **Verify** is on by default for `check`; `--no-verify` turns it off.
- **Writes:** only when the analyzed commit equals the checked-out `HEAD`. Otherwise `check` reports only.
  - Edits whose target file is modified relative to `HEAD` are skipped one by one with a reason.
  - Every write needs `y`, or `a` after at least one diff has been shown.
  - There is no `--yes`.
- **Run folders:** `<repo>/.releaseminion/runs/<run_id>/`. `.releaseminion/` is appended once to `<repo>/.git/info/exclude`; the user's `.gitignore` is never touched.
- **Keep the live-learned SDK behavior:** fresh session per run, batches of 4, salvage, 300 s analysis and 1800 s apply timeouts, tool-free analyst.
- **Errors:** user-facing errors are one or two plain lines plus a next step, never a traceback. `--debug` re-raises.
- **Tests:** offline only, with no key and no network. Model calls are monkeypatched.

## Review Focus

These five cases aren't covered by a feature test, so each gets its test in the task that owns the code:

1. **`check` from a subdirectory** of the repo works on the repo's top level. Owner: Task 2.
2. **A repo with no tags**, or whose only tag is `HEAD`, gets "No release tag found — run `releaseminion check <BASE>`" and exit 1, not a git error. Owner: Task 2.
3. **An ambiguous or missing package** in non-interactive use gets a message listing the candidates and a `--package-root` hint, with exit 1. Owner: Task 2.
4. **A target file modified in the working tree** has its edit skipped ("skipped: file has local changes"), while other edits are still offered. Owner: Task 5.
5. **A provider that rejects the key** (`ProviderError` with code `AUTH_ERROR`) gets "The AI provider rejected your key — run `releaseminion setup`." and exit 1. Owner: Task 6.

---

### Task 1: User config and provider presets

**Files:**
- Create: `src/releaseminion/userconfig.py`
- Test: `tests/test_userconfig.py`

**Interfaces:**
- Produces:
  - `release_home() -> Path`: returns `RELEASEMINION_HOME` if it's set, else `Path.home() / ".releaseminion"`.
  - `PRESETS: dict[str, Preset]` with `Preset(name: str, base_url: str, model: str, key_env: str)`:
    - `deepseek`: `https://api.deepseek.com/v1`, `deepseek-flash`, `DEEPSEEK_API_KEY`
    - `openai`: `https://api.openai.com/v1`, `gpt-4.1-mini`, `OPENAI_API_KEY`
    - `groq`: `https://api.groq.com/openai/v1`, `openai/gpt-oss-20b`, `GROQ_API_KEY`
    - `other`: `""`, `""`, `RELEASEMINION_API_KEY`
  - `UserConfig(provider: str, base_url: str, model: str, key_env: str, api_key: str)` (pydantic).
  - `load_user_config(home: Path | None = None) -> UserConfig | None`: returns `None` if `config.env` is missing.
  - `save_user_config(cfg: UserConfig, home: Path | None = None) -> Path`:
    - writes `config.env` with the lines `RELEASEMINION_PROVIDER=`, `RELEASEMINION_BASE_URL=`, `RELEASEMINION_MODEL=`, `RELEASEMINION_KEY_ENV=`, and `<key_env>=<api_key>`
    - applies `os.chmod(path, 0o600)` when it isn't on Windows
    - returns the path
  - `is_ai_configured(cfg: UserConfig | None) -> bool`
  - `activate(cfg: UserConfig | None, home: Path | None = None) -> None`:
    - sets `os.environ["OPENMINION_HOME"] = str(home/"openminion")` and `OPENMINION_DATA_ROOT = str(home/"openminion"/".openminion")` always
    - sets `os.environ[cfg.key_env] = cfg.api_key` when it's configured

- [ ] **Step 1: Write the tests**, using `monkeypatch.setenv("RELEASEMINION_HOME", str(tmp_path))`:
  - `test_release_home_env_override`
  - `test_save_load_roundtrip`: equal objects, and the file contains `DEEPSEEK_API_KEY=sk-test`
  - `test_load_missing_returns_none`
  - `test_is_ai_configured_requires_key`: an empty `api_key` gives `False`
  - `test_activate_overrides_shell_env`: with `OPENMINION_HOME=/elsewhere` set beforehand, it ends up `== str(tmp_path/"openminion")`, and `DEEPSEEK_API_KEY` is set
- [ ] **Step 2:** Run `.venv\Scripts\python -m pytest tests/test_userconfig.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement `userconfig.py`.
- [ ] **Step 4:** Run the full suite (`.venv\Scripts\python -m pytest -q`). Expected: all pass.
- [ ] **Step 5:** Commit with message `feat: per-user config and provider presets`.

### Task 2: Repo, range and package auto-detection

**Files:**
- Create: `src/releaseminion/detect.py`
- Test: `tests/test_detect.py` (extend the `tiny_repo` fixture usage; add a pyproject-bearing fixture in the test)

**Interfaces:**
- Consumes: `collectors._git`, `collectors._GitError`.
- Produces:
  - `class DetectError(Exception)`: its message is user-facing.
  - `repo_root(start: Path) -> Path`: runs `git rev-parse --show-toplevel`. Outside git it raises `DetectError("Not inside a git repository. cd into your project and run again.")`.
  - `default_base(repo: str, head: str = "HEAD") -> str`: the newest tag reachable from `head` whose commit differs from `head`'s commit.
    - Use `git tag --merged <head> --sort=-creatordate`, then the first tag with `rev-parse <tag>^{commit}` different from the head commit.
    - If there's none, raise `DetectError("No release tag found before HEAD. Run: releaseminion check <BASE>  (a tag, branch or commit)")`.
  - `detect_package_root(repo: str, ref: str) -> str`: reads `pyproject.toml` at `ref` (via `git show <ref>:pyproject.toml`).
    - Candidates, in order: `[tool.setuptools.packages.find].where` joined with the normalized `project.name`; then `src/<name>`; then `<name>`; then every `src/*/__init__.py` directory. Keep the ones that exist at `ref`.
    - Exactly one candidate: return it.
    - Otherwise raise `DetectError` listing up to 5 candidates plus "Pass --package-root <path>". With none, the message is "Could not find your Python package."
    - Project name normalization: lowercase, with `-` and `.` replaced by `_`.
  - `detect_docs_root(repo: str, ref: str) -> str`: returns `"docs"` if `docs/` exists at `ref`, else `"."`.
  - `ensure_excluded(repo: str, entry: str = ".releaseminion/") -> None`: appends `entry` to `<git-dir>/info/exclude` if it isn't present already, creating the file if needed.

- [ ] **Step 1: Write the tests** (a builder `_py_repo(tmp_path, pyproject, files, tags)` lives in the test):
  - `test_repo_root_from_subdirectory` (Review Focus 1): `repo_root(repo/"src"/"pkg") == repo`.
  - `test_repo_root_outside_git_raises`.
  - `test_default_base_picks_newest_tag_before_head`: tags `v1` then `v2`, with one extra commit after `v2`, gives `"v2"`.
  - `test_default_base_skips_tag_on_head`: `HEAD` tagged `v2` gives `"v1"`.
  - `test_default_base_no_tags_raises` and `test_default_base_only_tag_is_head_raises` (Review Focus 2): the message contains `"releaseminion check <BASE>"`.
  - `test_detect_src_layout`: name `Acme-SDK` with `src/acme_sdk/__init__.py` gives `"src/acme_sdk"`.
  - `test_detect_flat_layout`: `acme/__init__.py` gives `"acme"`.
  - `test_detect_ambiguous_raises_with_candidates` (Review Focus 3): there's no pyproject, `src/a/__init__.py` and `src/b/__init__.py` exist, and the message contains `src/a`, `src/b` and `--package-root`.
  - `test_ensure_excluded_idempotent`: called twice, the entry appears once and `.gitignore` doesn't exist.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `detect.py`. Parse TOML with `tomllib`.
- [ ] **Step 4:** Run the full suite. Expected: all pass.
- [ ] **Step 5:** Commit with message `feat: auto-detect repo, release range and package root`.

### Task 3: Extract the analysis pipeline from `analyze`

**Files:**
- Create: `src/releaseminion/pipeline.py`
- Modify: `src/releaseminion/cli.py` (the `analyze` body calls the pipeline; flags, output and exit codes unchanged)
- Test: `tests/test_pipeline.py`. Existing `tests/test_analyze_offline.py` must stay green unchanged.

**Interfaces:**
- Consumes: everything `analyze` uses today (collectors, crosscheck, doc_tools, schemas, merge, patcher, artifacts, `agent.run_analysis`).
- Produces:
  - `prepare_run(repo: str, base: str, head: str, *, package_root: str, docs_root: str, max_findings: int) -> RunBundle`: the deterministic part, with items and evidence and no model call. It raises `collectors._GitError`.
  - `analyze_run(bundle: RunBundle, *, agent_id: str, verify: bool, max_model_requests: int) -> RunBundle`:
    - calls `agent.run_analysis` through the module attribute, so tests can monkeypatch it
    - then merges and builds the patch, exactly as `analyze` does today
    - returns the filled bundle
    - with no items it returns the bundle unchanged and makes no model call
    - it lets `ModelRequestBudgetError`, `TurnTimeoutError`, `AgentOutputValidationError` and `ProviderError` propagate

- [ ] **Step 1: Write the tests:**
  - `test_prepare_run_has_items_without_model` on `tiny_repo` `v1..v2`: `len(bundle.items) >= 4` and every item has `evidence` (a list).
  - `test_analyze_run_no_items_no_model_call`: a monkeypatched `run_analysis` raises if it's called.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `pipeline.py` by moving the code out of `cli.analyze`, then make `cli.analyze` call `prepare_run` and `analyze_run`.
- [ ] **Step 4:** Run the full suite. Expected: all pass, including the unchanged `test_analyze_offline.py`.
- [ ] **Step 5:** Commit with message `refactor: extract analysis pipeline for reuse by check`.

### Task 4: `releaseminion setup`

**Files:**
- Create: `src/releaseminion/setup_cmd.py`
- Modify: `src/releaseminion/cli.py` (register the `setup` command)
- Test: `tests/test_setup_cmd.py`

**Interfaces:**
- Consumes: Task 1 (`PRESETS`, `UserConfig`, `save_user_config`, `load_user_config`, `activate`, `release_home`).
- Produces:
  - `write_openminion_profile(cfg: UserConfig, home: Path) -> Path`:
    - runs `[sys.executable, "-m", "openminion", "config", "init", "--provider", "openai", "--force"]` with `OPENMINION_HOME` and `OPENMINION_DATA_ROOT` set to the Task 1 paths
    - then patches `<home>/openminion/.openminion/agents.json`:
      - rename agent `openminion` to `releaseminion` (`name: "releaseminion"`, provider `openai`)
      - set `default_agent: "releaseminion"`
      - set `providers.openai.{base_url, model, api_key_env: cfg.key_env, max_tokens: 4096}`
      - set `security.tool_policy.{max_calls_per_run: 24, max_calls_per_tool: 12}`
    - raises `RuntimeError` with OpenMinion's stderr if init fails
    - returns the path of `agents.json`
  - `setup_cmd(provider: str | None, model: str | None, check: bool) -> None`, registered as the `setup` CLI command (`--provider`, `--model`, `--check/--no-check`, default `--check`). It:
    - prompts for the provider (default `deepseek`) when it's omitted
    - prompts for the base URL only for `other`
    - prompts for the model, defaulting to the preset's
    - asks for the key with `typer.prompt(..., hide_input=True)`; re-running offers to keep the existing key
    - saves the config and writes the profile
    - with `--check`, runs one `openminion.Agent(agent_id="releaseminion").run("Reply with OK", timeout_seconds=60)` after `activate`, then prints `Connection OK` or `Provider check failed: <code>: <message>` (exit 1)
    - finally prints "Done. Now run `releaseminion check` inside your project."

- [ ] **Step 1: Write the tests** (`RELEASEMINION_HOME=tmp_path`; `CliRunner(input=...)`):
  - `test_write_openminion_profile_patches_agents_json`: real `config init` (offline) gives `default_agent == "releaseminion"`, `providers.openai.api_key_env == "DEEPSEEK_API_KEY"`, `tool_policy.max_calls_per_run == 24`, and no `api_key` value anywhere in the file.
  - `test_setup_prompts_and_saves`: input `"deepseek\n\nsk-test\n"` with `--no-check` exits 0, `load_user_config().api_key == "sk-test"`, and the output contains `releaseminion check`.
  - `test_setup_check_failure_is_friendly`: a monkeypatched `openminion.Agent` raises `ProviderError`, giving exit 1 and `"Provider check failed"` with no `Traceback`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `setup_cmd.py`.
- [ ] **Step 4:** Run the full suite. Expected: all pass.
- [ ] **Step 5:** Commit with message `feat: releaseminion setup`.

### Task 5: Inline review and per-edit skip in the apply path

**Files:**
- Modify: `src/releaseminion/applier.py`
- Create: `src/releaseminion/review.py`
- Test: `tests/test_review.py`. Existing `tests/test_applier.py` stays green (the strict default is unchanged).

**Interfaces:**
- Consumes: `applier.run_apply`, `make_approval_callback`, `check_preconditions`.
- Produces:
  - `run_apply(..., strict: bool = True)`: with `strict=False`, `check_preconditions` only checks HEAD, and any edit whose `target_file` shows in `git status --porcelain -- <file>` is pre-marked `ledger[id] = "skipped: file has local changes"` and excluded from the agent prompt and the fallback.
  - `class InlineReview`: holds `console`, `prompt_fn: Callable[[str], str] = typer.prompt` and `state` (`all_approved: bool`, `quit: bool`, `shown: int`). `__call__(diff: str) -> bool` prints the diff and:
    - after `q`, returns `False` without prompting
    - after `a`, prints the diff and returns `True` without prompting
    - otherwise prompts `Apply this fix? [y]es / [n]o / [a]ll remaining / [q]uit` and maps `y` to `True`, `n` to `False`, `a` to setting `all_approved` and returning `True`, and `q` to setting `quit` and returning `False`
    - re-prompts on any other input
    - `shown` is incremented on every diff, so `a` is only possible after one diff, which this design guarantees

- [ ] **Step 1: Write the tests:**
  - `test_inline_review_answers`: scripted answers `["y","n","a"]` over 5 diffs give `[True, False, True, True, True]`, and `prompt_fn` is called 3 times.
  - `test_inline_review_quit`: `["q"]` over 3 diffs gives `[False, False, False]`, with 1 prompt.
  - `test_inline_review_reprompts_on_garbage`: `["x","y"]` gives `True`.
  - `test_nonstrict_skips_dirty_file_keeps_others` (Review Focus 4): on `tiny_repo`, with `README.md` modified and two edits (`docs/guide.md` and `README.md`), the idle fake agent from `test_applier.py` and `confirm=lambda d: True` give `ledger == {"E01": "applied", "E02": "skipped: file has local changes"}`.
  - `test_nonstrict_still_requires_head_match`: a wrong head commit raises `ApplyError` mentioning `HEAD`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `review.py` and the `strict` parameter.
- [ ] **Step 4:** Run the full suite. Expected: all pass.
- [ ] **Step 5:** Commit with message `feat: inline per-fix review and per-edit dirty skip`.

### Task 6: `releaseminion check`

**Files:**
- Create: `src/releaseminion/check_cmd.py`
- Modify: `src/releaseminion/cli.py` (register `check`; add a global `--debug` callback)
- Test: `tests/test_check_cmd.py`

**Interfaces:**
- Consumes: Tasks 1, 2, 3 and 5. Also `artifacts.write_run`, `artifacts.new_run_id`, and `applier.run_apply(strict=False)`.
- Produces `check(base: str | None = Argument(None), head: str = Argument("HEAD"), repo: Path | None, package_root: str | None, docs_root: str | None, verify: bool = True (--verify/--no-verify), dry_run: bool, max_findings: int = 10, max_model_requests: int = 16)`. In order:
  1. Run `activate(load_user_config())`.
  2. Detect the repo, base, package root and docs root (Task 2). A `DetectError` prints its message and exits 1.
  3. Call `prepare_run`.
  4. With no items, print `No docs drift found since <base>.`, write the run, and exit 0.
  5. If AI isn't configured: print the findings table with each hit as `path:line`, then `Run releaseminion setup to get AI-drafted fixes.`, write the run, and exit 0.
  6. Otherwise call `analyze_run`, then write the run to `<repo>/.releaseminion/runs/<run_id>/` and call `ensure_excluded`.
  7. Print the summary line `Found <n> docs problem(s) since <base>; <k> fix(es) ready.` and the table (the same columns as `analyze`).
  8. If there are no fixes, `--dry-run` is set, or the head commit differs from the checked-out `HEAD`:
     - print the patch path
     - for the head mismatch, also print `Fixes were drafted for <head>; check it out and re-run to apply.`
     - exit 0
  9. Otherwise call `run_apply(run_dir, repo, agent_id="releaseminion", confirm=InlineReview(...), max_model_requests=..., strict=False)` and write `apply-ledger.json`.
  10. Print `Applied <x>, skipped <y>. Review with: git diff   Undo with: git checkout -- <files>` and exit 0.

  Errors map to one line and exit 1:
  - `ProviderError` with `AUTH_ERROR`: `The AI provider rejected your key — run releaseminion setup.`
  - any other `ProviderError`: `AI provider error (<code>): <message>`
  - `TurnTimeoutError`: `The AI took too long; try again or use --max-findings 5.`
  - `ModelRequestBudgetError`: `<message> (raise --max-model-requests)`
  - `AgentOutputValidationError`: `The AI returned an unreadable answer; saved to <path>. Try again.`
  - `ApplyError`: its message

  `--debug` re-raises instead.

- [ ] **Step 1: Write the tests** (`RELEASEMINION_HOME=tmp_path/home`; a demo repo from `releaseminion.demo_repo.make_demo_repo` with `v1.0.0` and `v1.1.0` and `HEAD` at `v1.1.0`, plus one extra commit `git commit --allow-empty -m wip` so the default base is `v1.1.0`. Where a test needs `v1.0.0`, pass it explicitly):
  - `test_check_no_key_lists_findings_offline`: no config, `check v1.0.0` run from `repo/src` (cwd monkeypatched) exits 0; the output contains `README.md:` and `releaseminion setup`; `.releaseminion/runs/` exists and `.git/info/exclude` contains `.releaseminion/`.
  - `test_check_default_base_message`: no config, no args, prints `since v1.1.0`.
  - `test_check_applies_with_review`:
    - setup: config saved with a key, `pipeline.agent.run_analysis` monkeypatched to return one valid `DocEdit` for `docs/cli.md` (`--timeout 5` → `--timeout-seconds 5`) plus a CONFIRMED verdict, and `openminion.Agent` monkeypatched with the idle fake
    - input `y\n`, args `v1.0.0`
    - expect exit 0, `docs/cli.md` contains `--timeout-seconds 5`, and the output contains `Applied 1`
  - `test_check_dry_run_writes_nothing`: the same setup with `--dry-run`, so the file is unchanged and there's no prompt.
  - `test_check_head_mismatch_reports_only`: `check v1.0.0 v1.1.0` while `HEAD` is the wip commit leaves the file unchanged and prints `check it out and re-run`.
  - `test_check_auth_error_friendly` (Review Focus 5): `run_analysis` raises `ProviderError` with `code="AUTH_ERROR"`, giving exit 1, `rejected your key` and no `Traceback`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `check_cmd.py` and register it. For `ProviderError(code=...)` construction in tests, copy how `openminion` builds it (check `openminion.ProviderError.__init__`).
- [ ] **Step 4:** Run the full suite. Expected: all pass.
- [ ] **Step 5:** Commit with message `feat: releaseminion check — one command to find and fix docs drift`.

### Task 7: Install path and README

**Files:**
- Modify: `pyproject.toml` (add `[project.urls] Homepage = "https://github.com/MoriMomo/ReleaseMinion"`; confirm the `releaseminion` script entry), `README.md`, `STATUS.md`, `RELEASE.md` (v0.2.0 entry)

- [ ] **Step 1:** Rewrite the top of the README as a **Quick start** with exactly the 4 lines from spec §1. Move the current setup, usage and `run.bat` sections under `## Advanced (hackathon / power users)`, unchanged. Add `pip install git+https://github.com/MoriMomo/ReleaseMinion` as the alternative when pipx isn't installed.
- [ ] **Step 2: Clean-install check.**
  - Create a new venv, then `pip install <this repo path>` (non-editable).
  - `releaseminion --help` lists `setup` and `check`.
  - With `RELEASEMINION_HOME` set to a temp dir, `releaseminion check v1.0.0` inside a fresh demo repo (created with `python -m releaseminion.demo_repo`) prints findings and `releaseminion setup`.
  - Expected: exit 0 with no traceback.
- [ ] **Step 3:** Run the full suite. Expected: all pass.
- [ ] **Step 4:** Commit with message `docs: quick start for the one-command CLI`.

### Task 8 (owner present): Live end-to-end

- [ ] **Step 1:** In a temp home, run `releaseminion setup` with DeepSeek and your key. Expected: `Connection OK`.
- [ ] **Step 2:** Regenerate the demo repo, `cd demo-repo`, run `releaseminion check v1.0.0`, and answer `y`, `y`, `n`, `a`. Expected: fixes applied, `git diff` shows them, and the summary line is printed.
- [ ] **Step 3:** Record timings and any new SDK behavior in `FINDINGS_LOG.md`. Commit with message `docs: live check run notes`.
