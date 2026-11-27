# ReleaseMinion Hackathon #5 Finish — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn ReleaseMinion into an end-to-end "code changed, docs drifted, here is the fix, approve it" agent and ship the Hackathon #5 submission by Dec 17, 2026.

**Architecture:**
1. Deterministic Python extends the existing drift report with a code-vs-docs cross-check that gives file and line locations.
2. An analyst `Agent(output_type=AnalysisResult)` with read-only `@tool`s drafts structured edits. A verifier `subagent()` with the same tools judges each finding and each edit. Python merges, validates, diffs (difflib) and writes run artifacts.
3. A separate applier `Agent` (no `output_type`, because of upstream #883) writes edits through `@tool(dangerous=True)`. Each write is gated by `approval_callback`, and Python re-reads the file afterwards.

**Tech Stack:** Python 3.11.9, `openminion==0.1.24` (PyPI), pydantic v2, typer, rich, pytest, ruff, git CLI.

**Spec:** `docs/superpowers/specs/2026-11-27-releaseminion-hackathon-design.md`

## Global Constraints

- Python `3.11.9`; `openminion==0.1.24` pinned from PyPI in `releaseminion/.venv`. Bug repros use `openminion-dev/.venv` on latest `dev`.
- Never feed raw git diffs to the model. The model sees only structured findings and bounded excerpts from tools.
- Never write any file without an explicit human approval of that edit's exact diff. There is no auto-approve flag.
- Existing `collect` / `drift` / `verdict` behavior and their JSON stay unchanged. The new work is additive.
- `--max-model-requests` caps **agent runs** (`analyze --verify` = 2, `apply` = 1), checked before any model call. Range 1–30, default 8.
- `agents.json` keeps `default_agent: "releaseminion"` (workaround for F-003: `subagent()` ignores `parent.agent_id`).
- The analyst/verifier `Agent`s and the applier `Agent` are separate instances. The applier has no `output_type`.
- `.env`, `.venv/`, `.openminion*/` and `graphify-out/` are never committed. The sample run is scrubbed of keys and absolute home paths.
- Windows host: text files keep their original line endings (CRLF or LF) after an edit.
- Owner-only actions (not done by Claude): live duplicate check and filing of issues, Discord, DoraHacks, creating the public repo, pushing, recording the video.

## Review Focus

These five failures are not covered by a feature test, so each gets its test in the task that owns the code:

1. **Line endings:** a CRLF (Windows) doc with an LF `old_text` from the model still matches, and the file stays CRLF. Owner: Task 4.
2. **Zero or several matches:** `old_text` found 0 times or 2+ times causes the edit to be rejected with a reason and never applied. Owner: Task 4.
3. **Bad target file:** a model edit whose `target_file` is not named by any finding, or escapes the repo (`../`, absolute), is rejected. Owner: Task 5.
4. **No findings:** `analyze` with zero findings makes no model call, writes artifacts that say "no drift", and exits 0. Owner: Task 7.
5. **Repeated apply:** running `apply` a second time on an already-applied run is reported as "stale: old_text not found". It writes nothing and exits 1. Owner: Task 8.

---

## Week 1 (Nov 27 – Dec 3)

### Task 0: Baseline commit and dependency pin

**Files:**
- Modify: `pyproject.toml` (`"openminion>=0.1.24"` → `"openminion==0.1.24"`)
- Create: `tests/conftest.py`, `tests/test_smoke.py`

**Interfaces:**
- Produces: the pytest fixture `tiny_repo(tmp_path) -> Path`. It is a git repo with tags `v1` and `v2`:
  - `v1`: `src/pkg/__init__.py` has `__all__ = ["old_fn", "keep_fn"]`. `src/pkg/cli.py` has `sub.add_parser("run")`, `add_argument("--old-flag")` and `add_argument("--keep-flag")`. `docs/guide.md` mentions `` `old_fn` ``, `` `keep_fn` ``, `--old-flag` and `--keep-flag`. `README.md` mentions `` `keep_fn` ``.
  - `v2`: `old_fn` is replaced by `new_fn` in `__all__`, and `--old-flag` is replaced by `--new-flag`. The docs are unchanged.
  - Commits use `git -c user.name=t -c user.email=t@t`.

- [ ] **Step 1:** Write `test_tiny_repo_drift`. Run `compute_drift(collect_ref_facts(repo,"v1",package_root="src/pkg"), collect_ref_facts(repo,"v2",package_root="src/pkg"))` and assert that the findings include:
  - `("public_export","removed","old_fn")`
  - `("public_export","added","new_fn")`
  - `("cli_flag","removed","--old-flag")`
  - `("cli_flag","added","--new-flag")`
- [ ] **Step 2:** Run `.venv\Scripts\python -m pytest tests -v`. Expected: PASS. The existing code already supports this, so the test proves the fixture.
- [ ] **Step 3:** Pin the dependency and reinstall: `.venv\Scripts\python -m pip install -e ".[dev]"`. `pip show openminion` must report `0.1.24`.
- [ ] **Step 4:** Commit everything as the baseline: `git add -A`, then `git status`, and confirm `.env` is not listed. Commit message: `chore: baseline ReleaseMinion with test fixture`.

### Task 1: Bug track — re-verify and draft issues (owner files by Nov 30)

**Files:**
- Create: `bug_reports/F-001-router-rate-limit.md`, `F-002-default-agent.md`, `F-003-subagent-agent-id.md`, `F-004-missing-config.md`, `F-005-daemon-registry.md`
- Modify: `FINDINGS_LOG.md` (append a "Re-verified on dev @ <sha>" line to each finding)

- [ ] **Step 1:** In `openminion-dev`, run `git fetch origin && git checkout dev && git pull --ff-only` and record the new SHA. Run `.venv\Scripts\python -m pip install -e ".[dev]"` there.
- [ ] **Step 2:** Re-run the three probes from the README's "Running the OpenMinion Bug Probes" section. For each of F-001…F-005, record reproduces / fixed in `FINDINGS_LOG.md`.
- [ ] **Step 3:** For each finding that still reproduces, write `bug_reports/F-00X-*.md` in upstream issue format:
  - title in `area: summary` style, matching recent issues such as #882
  - version and SHA, Windows, Python 3.11.9
  - minimal offline repro (`echo` provider or the localhost stub)
  - expected vs actual
  - root-cause file:line
  - impact
  - a closing question: "Is a fix in scope for Hackathon #5?"

  F-001 covers the router-only part, and says "Related: #717, #759 (Retry-After)".
- [ ] **Step 4:** Commit with message `docs: draft upstream bug reports`. **Owner:** do a live duplicate search and file the issues by Nov 30, then paste the issue numbers back into each file. Also ask in Cortensor Discord for Portal access and confirm that `cortensor/community-projects` is the submission path. If Portal access arrives, add one live `analyze` run on `releaseminion-cortensor` to Task 7 Step 6.

### Task 2: Code-vs-docs cross-check

**Files:**
- Create: `src/releaseminion/crosscheck.py`
- Test: `tests/test_crosscheck.py`

**Interfaces:**
- Consumes: `RefFacts`, `DriftReport`, `Finding`, and `_list_files` / `_read_blobs` from `collectors.py`.
- Produces:
  - `collect_doc_texts(repo: str, ref: str, docs_root: str = "docs") -> dict[str, str]`: every `docs_root/**/*.md` plus the root `README.md` and `CHANGELOG.md` when present.
  - `class DocHit(BaseModel): path: str; line: int; text: str` (`line` is 1-based, `text` is stripped and at most 200 chars).
  - `class DocFinding(BaseModel): kind: Literal["stale_doc_ref","undocumented_surface"]; surface: str; symbol: str; hits: list[DocHit]; candidate_doc: str | None`
  - `find_mentions(docs: dict[str,str], surface: str, symbol: str) -> list[DocHit]`
  - `cross_check(report: DriftReport, head: RefFacts, head_docs: dict[str,str]) -> list[DocFinding]`

Matching rules, from the spec ("literal: backticked names and `--flag` tokens"):
- `public_export`: `` `symbol` `` or `` `symbol(`` inside backticks, or `symbol(`.
- `cli_flag`: `symbol` not followed by `[A-Za-z0-9-]`.
- `cli_subcommand`: the symbol as a whole word inside a backtick span.

How the two kinds are built:
- `stale_doc_ref`: a `removed` finding with at least one hit.
- `undocumented_surface`: an `added` finding with zero hits. Its `candidate_doc` is the path with the most hits for other head items of the same surface (ties go to the lowest path), or `None` if there are no hits.

- [ ] **Step 1:** Write the tests below, using `tiny_repo` v1→v2:
  - `test_stale_export_ref_located`: `stale_doc_ref` for `old_fn` with hit path `docs/guide.md` and the correct line number.
  - `test_stale_flag_ref_located`: the same for `--old-flag`.
  - `test_flag_prefix_not_matched`: `--old-flag-extra` in the docs is not a hit for `--old-flag`.
  - `test_undocumented_with_candidate`: `--new-flag` gives `undocumented_surface` with `candidate_doc == "docs/guide.md"`, because `--keep-flag` lives there.
  - `test_readme_and_changelog_scanned`: `collect_doc_texts` includes `README.md`.
  - `test_existing_drift_unchanged`: `compute_drift` output is byte-identical with and without the cross-check being run.
- [ ] **Step 2:** Run `pytest tests/test_crosscheck.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement the interfaces above in `crosscheck.py`.
- [ ] **Step 4:** Run `pytest tests -v`. Expected: all PASS. Run `ruff check src tests`. Expected: clean.
- [ ] **Step 5:** Commit with message `feat: code-vs-docs cross-check with file/line locations`.

### Task 3: Schemas and analysis items

**Files:**
- Create: `src/releaseminion/schemas.py`
- Test: `tests/test_schemas.py`

**Interfaces:**
- Consumes: `Finding` and `DriftReport` (delta), `DocFinding` (Task 2).
- Produces:
  - `AnalysisItem(finding_id: str, surface: str, change: str, symbol: str, kind: str | None, hits: list[DocHit], candidate_doc: str | None)`
  - `build_items(report: DriftReport, doc_findings: list[DocFinding]) -> list[AnalysisItem]`. IDs are `F01`, `F02`, … in report order, with doc findings merged onto their drift finding by `(surface, symbol)`.
  - `DocEdit(edit_id: str, finding_id: str, target_file: str, old_text: str, new_text: str, rationale: str)`
  - `ChangelogEntry(finding_id: str, text: str)`
  - `FindingAssessment(finding_id: str, user_facing: bool, severity: Literal["high","medium","low"], note: str)`
  - `AnalysisResult(assessments: list[FindingAssessment], edits: list[DocEdit], changelog: list[ChangelogEntry])`
  - `FindingVerdict(finding_id: str, verdict: Literal["CONFIRMED","DOWNGRADED","REJECTED"], reason: str)`
  - `EditVerdict(edit_id: str, verdict: Literal["ACCEPT","REJECT"], reason: str)`
  - `VerifierReport(findings: list[FindingVerdict], edits: list[EditVerdict])`

- [ ] **Step 1:** Write the tests:
  - `test_build_items_ids_stable`: two calls give the same ids.
  - `test_build_items_attaches_hits`: `old_fn` has a hit in `docs/guide.md`.
  - `test_verdict_literal_rejects_unknown`: `FindingVerdict(verdict="MAYBE")` raises `ValidationError`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `schemas.py`.
- [ ] **Step 4:** Run `pytest tests -v`. Expected: PASS.
- [ ] **Step 5:** Commit with message `feat: analysis and verifier schemas`.

### Task 4: Edit validation and diff building

**Files:**
- Create: `src/releaseminion/patcher.py`
- Test: `tests/test_patcher.py`

**Interfaces:**
- Consumes: `DocEdit` (Task 3).
- Produces:
  - `EditError(ValueError)`
  - `locate(text: str, old_text: str) -> tuple[int, int]`: the char span of the single match after normalizing `\r\n`→`\n` on both sides for matching. Raises `EditError("old_text not found")` or `EditError("old_text matches N times")`.
  - `apply_to_text(text: str, edit: DocEdit) -> str`: replaces the match and keeps the file's dominant line ending in `new_text`.
  - `build_patch(edits: list[DocEdit], files: dict[str, str]) -> tuple[str, dict[str, str]]`: returns the combined unified diff (`difflib.unified_diff`, `a/` and `b/` prefixes) and a map of `edit_id` to rejection reason for edits that failed `locate`. Edits to the same file are applied in list order.

- [ ] **Step 1:** Write the tests:
  - `test_single_match_replaced`
  - `test_zero_matches_rejected`: the reason contains "not found" (Review Focus 2).
  - `test_multiple_matches_rejected`: the reason contains "matches 2 times" (Review Focus 2).
  - `test_crlf_file_lf_old_text`: matches, and the result contains `\r\n` and no bare `\n` (Review Focus 1).
  - `test_utf8_preserved`: the text `résumé ✓` survives the edit.
  - `test_patch_two_files`: the diff has both `--- a/docs/guide.md` and `--- a/README.md` headers.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `patcher.py`.
- [ ] **Step 4:** Run `pytest tests -v`. Expected: PASS.
- [ ] **Step 5:** Commit with message `feat: deterministic edit validation and unified diff`.

### Task 5: Verifier merge

**Files:**
- Create: `src/releaseminion/merge.py`
- Test: `tests/test_merge.py`

**Interfaces:**
- Consumes: Task 3 schemas.
- Produces:
  - `MergedResult(items: list[AnalysisItem], assessments: list[FindingAssessment], accepted_edits: list[DocEdit], dropped: dict[str, str], changelog: list[ChangelogEntry], unverified: list[str])`. `dropped` maps an `edit_id` or `finding_id` to its reason.
  - `merge(items: list[AnalysisItem], analysis: AnalysisResult, verifier: VerifierReport | None) -> MergedResult`

Rules:
- A `REJECTED` finding drops its edits and its changelog entry.
- `DOWNGRADED` lowers severity by one step (high→medium→low).
- An edit with `REJECT` is dropped.
- A verdict for an unknown id is ignored.
- An edit or finding with no verdict is kept and listed in `unverified`.
- With `verifier=None`, everything is unverified.
- An edit is dropped with reason "target not in findings" if its `target_file` is not among its finding's hit paths or `candidate_doc`, or with reason "unsafe path" if it is absolute or contains `..`.

- [ ] **Step 1:** Write the tests:
  - `test_rejected_finding_drops_edits`
  - `test_rejected_edit_keeps_finding`
  - `test_downgrade_lowers_severity`
  - `test_missing_verdict_is_unverified`
  - `test_unknown_ids_ignored`
  - `test_edit_outside_findings_dropped` and `test_edit_path_traversal_dropped` (Review Focus 3)
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `merge.py`.
- [ ] **Step 4:** Run `pytest tests -v`. Expected: PASS.
- [ ] **Step 5:** Commit with message `feat: verifier merge rules`.

### Task 6: Read-only tools

**Files:**
- Create: `src/releaseminion/doc_tools.py`
- Test: `tests/test_doc_tools.py`

**Interfaces:**
- Consumes: `_git` and `_read_blobs` (collectors), `find_mentions` (Task 2).
- Produces:
  - `read_doc_excerpt(repo: str, ref: str, path: str, symbol: str, context: int = 6, max_chars: int = 4000) -> str`: the lines around each mention, prefixed with line numbers. Returns `"no mention"` if there is none.
  - `read_source_symbol(repo: str, ref: str, symbol: str, package_root: str, max_chars: int = 4000) -> str`: the source segment of the top-level `def` or `class` named `symbol`, found via AST (`ast.get_source_segment`). Returns `"not found"` otherwise.
  - `search_docs(repo: str, ref: str, term: str, docs_root: str = "docs", limit: int = 20) -> list[DocHit]`
  - `make_read_tools(repo: str, base_ref: str, head_ref: str, package_root: str, docs_root: str) -> list`: returns three `@tool(min_scope="READ_ONLY", idempotent=True)` closures.
    - `doc_excerpt(path: str, symbol: str) -> str` (head ref)
    - `source_symbol(symbol: str, side: str) -> str` (`side` is `"base"` or `"head"`)
    - `doc_search(term: str) -> str` (JSON-encoded hits, head ref)

  Paths that are absolute or contain `..` return `"invalid path"`.

- [ ] **Step 1:** Write the tests:
  - `test_excerpt_has_line_numbers`
  - `test_source_symbol_base_vs_head`: `old_fn` is found at `v1` and "not found" at `v2`.
  - `test_search_docs_hits`
  - `test_excerpt_bounded`: output length ≤ `max_chars`.
  - `test_invalid_path_rejected`
  - `test_make_read_tools_returns_three_decorated`: each has the `tool_decl` attribute.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `doc_tools.py`.
- [ ] **Step 4:** Run `pytest tests -v`. Expected: PASS.
- [ ] **Step 5:** Commit with message `feat: read-only git-ref doc and source tools`.

### Task 7: `analyze` command, artifacts and telemetry

**Files:**
- Create: `src/releaseminion/artifacts.py`
- Modify: `src/releaseminion/agent.py` (add the analyst and verifier), `src/releaseminion/cli.py` (add `analyze`), `.gitignore` (add `artifacts/`)
- Test: `tests/test_artifacts.py`, `tests/test_analyze_offline.py`

**Interfaces:**
- Consumes: Tasks 2–6.
- Produces:
  - `new_run_id() -> str`: the format is `YYYYMMDDTHHMMSSZ-xxxx` (UTC time plus 4 hex chars).
  - `write_run(run_dir: Path, bundle: RunBundle) -> None` and `load_run(run_dir: Path) -> RunBundle`
  - `RunBundle(run_id, repo, base_ref, head_ref, head_commit, items, analysis, verifier, merged, patch, telemetry)`
  - The run folder holds `facts.json`, `drift.json`, `analysis.json`, `verifier.json`, `merged.json`, `patch.diff`, `DRIFT_REPORT.md`, `CHANGELOG_DRAFT.md` and `telemetry.json`.
  - `run_analysis(items: list[AnalysisItem], tools: list, *, agent_id: str, session_id: str, verify: bool, max_model_requests: int) -> tuple[AnalysisResult, VerifierReport | None, dict]`. The dict is telemetry, with one entry per run: `{"name", "elapsed_ms", "stats"}`, where `stats` is the SDK's `AgentRunResult.stats`. It raises `ModelRequestBudgetError` when the planned runs exceed `max_model_requests`.
  - CLI: `analyze <base> <head> --repo --package-root --docs-root --max-findings --max-model-requests --agent --verify --json --out artifacts`. It prints the run id and a summary table (finding, assessment, verifier verdict, edit count). Exit codes match `verdict`: 1 for git, provider or budget errors, 2 for a schema error.
  - `session_id = f"releaseminion-{run_id}"`.
  - The analyst prompt includes the items as compact JSON (no raw diffs) and a rule: "edit only files listed in an item's hits or candidate_doc".
  - The verifier gets the items plus the analyst's edits and returns `VerifierReport` through `subagent(parent, tools=read_tools, output_type=VerifierReport, timeout_seconds=180)`.

- [ ] **Step 1:** Write the tests:
  - `test_run_roundtrip`: `write_run` then `load_run` gives an equal bundle.
  - `test_analyze_no_findings_no_model_call` (Review Focus 4): with `v1..v1`, `analyze` exits 0, writes `DRIFT_REPORT.md` containing "No drift", and a monkeypatched `run_analysis` that fails the test if it is called.
  - `test_analyze_budget_exceeded`: `--verify --max-model-requests 1` exits 1 with "budget exceeded".
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `artifacts.py`, then `run_analysis` in `agent.py` (`Agent(agent_id=..., instructions=..., output_type=AnalysisResult, tools=read_tools, session_id=...)`), then the `analyze` CLI command.
- [ ] **Step 4:** Run `pytest tests -v`. Expected: PASS.
- [ ] **Step 5:** Check whether `openminion 0.1.24` exposes a per-run tool-call cap (search the venv for `max_calls_per_run` in tool policy config).
  - If it does, set it in `.openminion-runtime/.openminion/agents.json` and note it in the README.
  - If it doesn't, add finding F-008 to `FINDINGS_LOG.md`: "no per-run model/tool request cap in SDK `Agent`".
- [ ] **Step 6 (live, owner present):** `.\run.bat analyze v0.1.20 dev --repo ..\openminion-dev --verify`. Expected: exit 0, an `artifacts/<run_id>/` folder, `patch.diff` non-empty or every edit dropped with reasons, and `telemetry.json` with 2 runs. Record latency and tool rounds in `FINDINGS_LOG.md`.
- [ ] **Step 7:** Commit with message `feat: analyze command with verifier subagent and run artifacts`.

### Task 7b: Find the natural false positive (demo)

**Files:**
- Create: `docs/demo-script.md`

- [ ] **Step 1:** Build the analysis items with no model call: a throwaway Python snippet that calls `collect_ref_facts`, `compute_drift`, `collect_doc_texts`, `cross_check` and `build_items`. Do not add a CLI flag for this. Run it for these ref pairs: `v0.1.20..v0.1.24`, `v0.1.23..v0.1.24`, `v0.1.24..dev` and `4bdc03a5a..dev`. List items that are not user-facing, such as flags only in test or dev CLIs, `_`-prefixed or internal module exports, or symbols documented under another name.
- [ ] **Step 2:** Run live `analyze --verify` on the best pair, up to 3 times. Record which runs produced `REJECTED` or `DOWNGRADED`.
- [ ] **Step 3:** Write `docs/demo-script.md` with the chosen pair, the expected rejection and the 5-step demo from spec §10. If no pair rejects reliably, write down the fallback: commit the run where it happened, and say so in the README.
- [ ] **Step 4:** Commit with message `docs: demo script with natural false positive`.

## Week 2 (Dec 4 – Dec 10)

### Task 8: `apply` with approval and read-back

**Files:**
- Create: `src/releaseminion/applier.py`
- Modify: `src/releaseminion/cli.py` (add `apply`)
- Test: `tests/test_applier.py`

**Interfaces:**
- Consumes: `load_run` (Task 7). The edits to apply are `bundle.merged.accepted_edits`, and the commit to check is `bundle.head_commit`. Also `locate` and `apply_to_text` (Task 4), and `DocEdit`.
- Produces:
  - `ApplyError(RuntimeError)`
  - `check_preconditions(repo: str, head_commit: str, files: list[str]) -> None`: raises if `git rev-parse HEAD != head_commit` or if `git status --porcelain -- <files>` is non-empty.
  - `make_apply_tool(repo: str, edits: dict[str, DocEdit], ledger: dict[str, str])`: returns an `@tool(dangerous=True)` function `apply_doc_edit(edit_id: str) -> str`. It reads the file from disk, re-validates with `locate`, writes with `apply_to_text` (bytes preserved via `newline=""`), then reads back. It records `ledger[edit_id]` as one of `"applied"`, `"stale: old_text not found"`, `"readback_failed"` or `"unknown edit"`.
  - `make_approval_callback(edits: dict[str, DocEdit], repo: str, confirm: Callable[[str], bool]) -> Callable[[str, dict, str], bool]`: renders that edit's diff and returns `confirm(diff_text)`. On denial it records `ledger[edit_id] = "denied"`.
  - `run_apply(run_dir: Path, repo: str, *, agent_id: str, confirm, max_model_requests: int) -> dict[str, str]`: returns the ledger. It uses an applier `Agent(agent_id=..., tools=[apply_doc_edit], forced_tools=["apply_doc_edit"], session_id=f"releaseminion-{run_id}")` with no `output_type`, and passes `approval_callback=` to `run()`. The prompt lists the accepted edit ids and asks the agent to call `apply_doc_edit` once per id.
  - CLI `apply --run-id <id> --repo --agent --max-model-requests --out artifacts`. `confirm` is `typer.confirm("Apply this edit?")` after printing the diff. It prints the ledger table. Exit 0 only if every edit is `applied` or `denied`. Edits that were never attempted are marked `"not attempted"`, and any of those, or any stale or failed edit, gives exit 1.

- [ ] **Step 1:** Write the tests. They call the tool function and callback directly, with no model:
  - `test_apply_tool_writes_and_reads_back`
  - `test_apply_tool_stale_second_run` (Review Focus 5): the second call gives `"stale: old_text not found"` and the file is unchanged.
  - `test_denied_writes_nothing`
  - `test_precondition_dirty_tree`
  - `test_precondition_wrong_head`
  - `test_crlf_preserved_on_disk`
  - `test_unknown_edit_id`
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `applier.py` and the CLI command.
- [ ] **Step 4:** Run `pytest tests -v`. Expected: PASS.
- [ ] **Step 5 (live, owner present):** In `openminion-dev`, check out the run's head commit on a scratch branch (`git switch -c rm-demo <head_commit>`). Run `.\run.bat apply --run-id <id> --repo ..\openminion-dev`, approve one edit and deny one. Expected: the ledger shows `applied` and `denied`, `git -C ..\openminion-dev diff` shows only the approved edit, and the exit is 0. Then run `git checkout -- .` there.
  - If the SDK rejects the tool (upstream #883 or a similar issue), record it as a finding and fall back: Python calls the same tool function after `confirm`, and the README says so.
- [ ] **Step 6:** Commit with message `feat: approval-gated apply with read-back verification`.

### Task 9: Sample run and fix PRs

**Files:**
- Create: `examples/sample-run/` (a scrubbed copy of the best live `analyze` run, plus `apply-ledger.json`)
- Create: `scripts/scrub_run.py`: `scrub(run_dir: Path, out_dir: Path) -> None` replaces the user's home path with `~` and removes any value matching `sk-[A-Za-z0-9]{10,}` or the `.env` key values
- Test: `tests/test_scrub.py`

- [ ] **Step 1:** Write `test_scrub_removes_home_and_keys`.
- [ ] **Step 2:** Run it. Expected: FAIL.
- [ ] **Step 3:** Implement `scrub_run.py`.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5:** Run `scrub` into `examples/sample-run/`. Run `grep -rn "sk-\|C:\\\\Users" examples/`. Expected: no output.
- [ ] **Step 6:** Commit with message `docs: committed sample live run`.
- [ ] **Step 7 (only for issues the maintainers acknowledged):** For each, branch off `openminion-dev` `dev` (`fix/<issue>-<slug>`) and write the regression test first. F-004: an explicit missing `--config` exits non-zero in skill and retrieve config loading. F-003: `subagent()` inherits `parent.agent_id`. Then:
  - Implement the minimal fix.
  - Run upstream `make ci-check` or its Windows equivalent.
  - Commit `fix(<scope>): <summary>` with `Refs #N`.

  **Owner** pushes the branch to their fork and opens the PR.

## Week 3 (Dec 11 – Dec 17)

### Task 10: Submission docs

**Files:**
- Modify: `README.md`. Add:
  - an "Architecture" diagram, copied from spec §8
  - `analyze` / `apply` usage
  - exit codes
  - an honest note on what `--max-model-requests` counts
- Create:
  - `LICENSE` (MIT)
  - `STATUS.md` (status, roadmap, known issues)
  - `RELEASE.md` (v0.1.0 changelog)
  - `BUILDING_BLOCKS_TESTED.md`: one row per SDK block (Agent and profiles, `output_type`, read-only `@tool`, dangerous `@tool` + `approval_callback`, `subagent()` with tools, sessions, errors and budget). Each row says what was used, worked or broke, with evidence (file, test, or sample-run artifact).
  - `WHAT_WE_LEARNED.md`: actionable feedback drawn from F-001…F-008 and the live telemetry, with issue links.

- [ ] **Step 1:** Write the files.
- [ ] **Step 2:** Do a fresh-clone check. Run `git clone . %TEMP%\rm-check`, create a new venv there, `pip install -e ".[dev]"`, `pytest`, and `releaseminion drift v0.1.20 dev --repo <openminion-dev>`. Expected: tests pass and drift prints its table, with no `.env` needed.
- [ ] **Step 3:** Commit with message `docs: submission docs`.

### Task 11: Package and submit (owner-driven)

- [ ] **Step 1 (owner):** Create the public GitHub repo `releaseminion` and push `main`.
- [ ] **Step 2:** Prepare the community-projects change on a `dev-<userid>` branch of the owner's fork:
  - copy the project into `apps/releaseminion/`, without `.venv`, artifacts or `.env`
  - add a `PROJECTS.yml` entry (`name: releaseminion`, `category: apps`, `status: active`, `version: v0.1.0`, `tags: [openminion, release, docs-drift, agent]`)
  - draft the PR body, modelled on PRs #101 and #109: summary, standalone repo link, video link, SDK workflow, building blocks, findings and issue links, how to run, and a checklist
- [ ] **Step 3 (owner):** Record the 2–4 minute video from `docs/demo-script.md`. Upload it and register the DoraHacks BUIDL.
- [ ] **Step 4 (owner):** Open the PR titled `[Hackathon #5] feat(apps): add releaseminion (v0.1.0, MIT, OpenMinion 0.1.24)` by **Dec 17**. Add the DoraHacks link as a PR comment.

---

**Cut order if behind:**
1. Portal stretch goal
2. The second fix PR
3. Changelog entries in `analyze` (keep the doc edits)
4. `verdict --verify` polish
