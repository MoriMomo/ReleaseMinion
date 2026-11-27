# ReleaseMinion — Hackathon #5 Finish Plan (Design)

Date: 2026-11-27 · Deadline: submit Dec 17, 2026 (hard cutoff Dec 19, 14:59 WIB)
Budget: ~20 h/week of the owner's time ≈ 60 h total; Claude writes most code.

## 1. Intent

Win a placement in Cortensor Hackathon #5 with ReleaseMinion, a release-readiness
assistant for OpenMinion. Of the 20 current entries, three are release tools
(community-projects PRs #94, #101, #109). All three audit one snapshot of a repo
for hygiene (README, LICENSE, secrets). None compares **two versions** to find
code-to-docs drift and propose the fix. That comparison is ReleaseMinion's angle.
The finished story is: "code changed, docs drifted, here is the fix, approve it."

Scoring weights: functionality 25%, building-block findings 25%, SDK usage 20%,
reproducibility/demo 20%, Cortensor relevance 10%. Bonus: substantive fix PRs.

## 2. Current state (already built, keep)

- `collect` / `drift`: deterministic, offline. Uses `git cat-file` and AST to
  collect `__all__` exports, CLI subcommands/flags, and doc symbol refs.
  Produces a severity-ordered, capped `DriftReport`.
- `verdict`: an `Agent(output_type=ReadinessVerdict)` plus an optional
  `subagent()` note. A `max_model_requests` budget is enforced before model calls.
- `FINDINGS_LOG.md`: findings F-001…F-007 from probes on `dev @ 4bdc03a5a`.
- Local git repo with nothing committed yet. Two separate Python 3.11.9 venvs.

## 3. Goals

1. **`analyze`**: the agent assesses each drift finding and drafts concrete fixes
   as **structured edits** (`target_file`, `old_text`, `new_text`, `rationale`),
   plus changelog entries. Python, not the model, turns the edits into a unified
   diff.
2. **Verifier with evidence**: a `subagent()` that has read-only `@tool`s.
   It can mark each finding `CONFIRMED`, `DOWNGRADED`, or `REJECTED`, and
   that verdict changes the result instead of only adding a note.
3. **`apply`**: a human-approved write. The edits are applied through
   `@tool(dangerous=True)` gated by `approval_callback`, which shows the diff.
   Python then re-reads the file to confirm the change.
4. **Run artifacts** in `artifacts/<run_id>/`: `facts.json`, `drift.json`,
   `analysis.json`, `DRIFT_REPORT.md`, `CHANGELOG_DRAFT.md`, `patch.diff`,
   `telemetry.json` (agent runs, latency, tool calls, errors).
5. **Reproducibility**: offline pytest suite, a frozen fixture, and one
   committed sample live run (`examples/sample-run/`) as runtime proof.
6. **Bug track**: re-verify findings on the latest `dev`, file 3–5 issues
   this week, and open 1–2 fix PRs after maintainers acknowledge.
7. **Submission package**: public repo, community-projects PR, docs, and a
   2–4 minute video.

SDK building blocks exercised (target 7): Agent and provider profiles; typed
`output_type`; read-only `@tool`; dangerous `@tool` + `approval_callback`;
`subagent()` delegation with tools; sessions (`session_id` per run, so `apply`
continues the analyze session); error handling and diagnostics
(`ProviderError`, `AgentOutputValidationError`, budget).

## 4. Non-goals

- Memory, skills (`SKILL.md`), the `compare` command, pacer/token-bucket, and the
  salvage module from the HANDOFF. These are cut for time.
- A web UI or GitHub Pages dashboard.
- Portal mode, unless Portal access arrives. If it does, the stretch goal is
  one live `analyze` run on `releaseminion-cortensor`, recorded in
  BUILDING_BLOCKS_TESTED.
- Analyzing repos other than OpenMinion beyond what the collectors already
  support.

## 5. Anti-goals (a failure even if it "works")

- Feeding raw git diffs to the model.
- Writing any file without an explicit human approval of the exact diff.
- A verifier that cannot change the outcome.
- Breaking the offline, key-free `collect`/`drift` path.
- Committing secrets. `.env` stays ignored, and the sample run is scrubbed.
- Filing an upstream issue before the owner does a live duplicate check.

## 6. Constraints

- `openminion==0.1.24` from PyPI in `releaseminion/.venv`. Bug repros use
  `openminion-dev/.venv` on the latest `dev`.
- **Upstream #883**: `Agent(output_type=...)` raises on policy
  confirmation or denial. So the typed analyst agent and the approval-gated
  applier agent must be **separate `Agent` instances**. The applier has no
  `output_type`.
- **F-003**: `subagent()` ignores `parent.agent_id`. The verifier runs under
  `default_agent`, so `agents.json` keeps `default_agent: "releaseminion"`.
- The model is DeepSeek through the `releaseminion` profile. There is no
  Portal key yet (the `CORTENSOR_API_KEY` placeholder is 1 character).
- Budget — *builder's call*: `--max-model-requests` caps **agent runs**
  (`analyze` with verification is 2, `apply` is 1), checked before any call.
  - Real model requests per run (tool rounds) are **measured**, not capped,
    and recorded in `telemetry.json` from run stats.
  - A per-run tool-call cap is set through the SDK's tool policy if it is
    available in 0.1.24; otherwise this is noted as a finding.
  - The help text says plainly what the option counts.

## 7. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (picked)** | Deepen drift end to end (analyze → verify → apply) plus a bug track plus docs and video | Uses the unique angle; ~7 SDK blocks; fits 60 h with buffer |
| B | Full HANDOFF scope (adds memory, skills, compare, Portal mode, pacer, salvage) | Most SDK coverage on paper. ~2 full-time weeks, so risk of half-done features hurting the 25% functionality score |
| C | Bug bonus first, ReleaseMinion mostly as-is | Bonus is discretionary and depends on maintainer timing. Leaves SDK usage (20%) weakest |

The owner picked **A** on 2026-11-27.

## 8. Design

### Pipeline
```
collect(base), collect(head) ─► compute_drift ─► DriftReport (capped)
        │                                            │
        ▼                                            ▼
  read-only tools  ◄──────────  Analyst Agent (output_type=AnalysisResult)
  (excerpt readers)             per finding: assessment + structured edits
        │                       + changelog entries
        └────────────────►  Verifier subagent (same read-only tools,
                             output_type=VerifierReport)
                             CONFIRMED / DOWNGRADED / REJECTED per finding
                                             │
                     Python merge: REJECTED findings and their edits dropped,
                     DOWNGRADED lowers severity. Validate every edit:
                     old_text occurs exactly once in the target file
                     at the head ref. Build patch.diff with difflib.
                                             │
                                  artifacts/<run_id>/  (no writes to repo)
                                             │
  apply --run-id X ─► Applier Agent (no output_type) with
                      @tool(dangerous=True) apply_doc_edit
                      approval_callback prints the diff → human y/n
                      ─► Python read-back: file now contains new_text,
                         no longer contains old_text
```

### Code-vs-docs cross-check (new deterministic stage) — *builder's call*
Today's drift report compares each surface separately and never checks code
against docs. It also has no file or line locations. The model would have to
invent edit targets, so Python adds a head-ref cross-check as **new surfaces**.
These are additive: the existing ones and their JSON stay unchanged.
- `stale_doc_ref`: a symbol or flag that was removed (or renamed away) between
  the refs but is still mentioned in head docs. Carries `path` and `line`.
- `undocumented_surface`: an export, subcommand, or flag that was added between
  the refs and is mentioned nowhere in head docs. Carries the best candidate
  doc (the doc that documents its sibling subcommand or module) or `null`.
- The scanned docs grow to `docs/**/*.md` plus the root `README.md` and
  `CHANGELOG.md`.
- Matching is literal: backticked names and `--flag` tokens.

The analyst edits only files named by these findings. For
`undocumented_surface` with no candidate doc, it drafts a changelog entry only,
with no doc edit.

### Read-only tools (`min_scope="READ_ONLY"`, `idempotent=True`)
- `read_doc_excerpt(path, symbol)` returns lines around each mention of
  `symbol` in a doc at the head ref. Bounded: at most N lines or chars.
- `read_source_symbol(ref, symbol)` returns the definition and signature of a
  symbol at a git ref, using `git show` plus AST. Bounded.
- `search_docs(ref, term)` returns path and line hits for a literal term in
  the head-ref docs. This lets the verifier check "is it really undocumented?"
- All three read through git objects for a named ref, never the working tree,
  so results match the analyzed refs.

### What the verifier judges — *builder's call*
The verifier receives the findings **and** the analyst's edits. It returns two
lists:
- **Per finding:** is this real, user-facing drift? `CONFIRMED`,
  `DOWNGRADED` (real but minor, for example internal or private), or
  `REJECTED` (not drift, for example it is already documented elsewhere).
- **Per edit:** is the drafted fix correct? `ACCEPT` or `REJECT` with a reason.

A rejected edit is dropped even if its finding is confirmed. A rejected
finding drops all its edits.

### Apply safety
- `apply` only runs if the target repo's working tree is at the head commit and
  the files it touches have no uncommitted changes. That way `git checkout -- <file>`
  fully undoes it.
- Each edit is re-validated at apply time: `old_text` must match exactly once.
- The approval prompt shows the per-file unified diff. Denial means nothing is
  written, and that is reported as a normal outcome, not an error.
- Python checks afterwards that the applier actually called the tool (a tool
  call count greater than 0 for approved edits). It also re-reads each file
  from disk. Any mismatch exits non-zero.

### CLI after this work
`collect`, `drift`, `verdict` (kept), `analyze <base> <head> [--verify] [--json]`,
`apply --run-id <id>` (always interactive: every edit's diff is approved
through `approval_callback`; there is no auto-approve flag, which is the
*builder's call*), each with
`--repo`, `--agent`, `--max-findings`, `--max-model-requests` where relevant.

### Tests (offline, no API key)
- collectors and delta against a tiny temporary git repo built in the test
- edit validation and diff generation (exactly-once rule, multiple files,
  CRLF preservation on Windows)
- the merge step (REJECTED or DOWNGRADED handling)
- the apply guard (dirty tree, wrong HEAD), read-back, and denial path, with
  the agent layer replaced by a fake
- the budget check

Live model runs are proven by the committed sample run rather than run in CI.

## 9. Bug track (owner-in-the-loop)

1. Re-run the probes on the latest `dev`, which is 24 commits ahead. None of
   the bug files have changed yet.
2. Candidates, with the owner doing the live duplicate check before filing:
   - F-002 (default_agent crash)
   - F-003 (subagent drops agent_id)
   - F-004 (explicit missing `--config` succeeds)
   - F-005 (`daemon_registry` crash)
   - F-001, router-specific part only: link #717 and #759 for the Retry-After
     overlap
3. File by **Nov 30**, because upstream gets about 25 new issues a week.
4. After acknowledgment, send fix PRs off `dev`. F-004 and F-003 come first:
   both are small and F-003 directly affects ReleaseMinion. Follow upstream
   CONTRIBUTING (commit format, `Refs #N`).

## 10. Submission package

- Standalone public GitHub repo `releaseminion` (MIT).
- PR to `cortensor/community-projects` adding `apps/releaseminion/`, from a
  `dev-<userid>` branch. Title:
  `[Hackathon #5] feat(apps): add releaseminion (v0.1.0, MIT, OpenMinion 0.1.24)`.
- Required files: `README.md`, `STATUS.md`, `RELEASE.md`, `LICENSE`, a
  `PROJECTS.yml` entry, `BUILDING_BLOCKS_TESTED.md`, `WHAT_WE_LEARNED.md`.
  The last two are drawn from FINDINGS_LOG and live-run telemetry.
- DoraHacks BUIDL registration with the link added to the PR.
- **Demo video (2–4 min)**:
  1. `drift v0.1.20 dev` (offline)
  2. `drift 4bdc03a5 dev`, live-catching the new skill CLI flags
     (`--repository-root`)
  3. `analyze --verify`, showing the verifier rejecting or downgrading one
     finding. **Owner decision (2026-11-27):** use a *natural* false positive.
     Pick a real ref pair where the deterministic stage flags something that
     is not user-facing drift, such as an internal or private flag, a
     test-only export, or a symbol already documented under another name.
     The verifier then rejects it honestly. Nothing is planted or staged.
     Finding that ref pair is an early week-1 task. If none produces a
     rejection reliably, fall back to committing a live run where it
     happened, and say so in the README.
  4. `apply` with the approval prompt, then the read-back check
  5. `git diff` of the applied docs

## 11. Schedule

| Week | Dates | Exit gate |
|---|---|---|
| 1 | Nov 27 – Dec 3 | Bugs re-verified and filed by Nov 30. Schemas, read-only tools, `analyze` and artifacts working live. Tests for edits and diffs. |
| 2 | Dec 4 – Dec 10 | Verifier merge, `apply` with approval and read-back, full offline test suite green, sample run committed, fix PR(s) if acknowledged. |
| 3 | Dec 11 – Dec 17 | Docs set, fresh-clone install test, video recorded, public repo plus community-projects PR plus DoraHacks submitted **Dec 17**. |

Buffer: Dec 18–19. Cut order if behind: Portal stretch → second fix PR →
changelog entries in `analyze` (keep doc edits) → `verdict --verify` polish.

## 12. Owner to-dos (cannot be done by Claude)

- Live duplicate check and filing of each upstream issue. Watch for
  maintainer acknowledgment.
- Ask in Cortensor Discord for Portal access. Confirm the community-projects
  PR is the official submission path.
- Register the DoraHacks BUIDL. Create the public GitHub repo.
- Do the live model runs that are recorded as evidence, and record the video.

## 13. Left to the builder

Prompt wording, exact schema field names, artifact Markdown layout, excerpt
size limits, test file layout, run_id format.
