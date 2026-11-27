## Summary

Adds **`releaseminion`** (`v0.1.0`, MIT, `openminion==0.1.24`) under `apps/releaseminion/` for **Cortensor Hackathon #5**.

- **Standalone repo:** <https://github.com/<you>/releaseminion>
- **Demo video (2–4 min):** <link>
- **DoraHacks BUIDL:** <link>

## What it does

**Code changed, docs drifted, here is the fix, approve it.** ReleaseMinion compares two git refs of a Python SDK:
1. Deterministic collectors and a code-vs-docs cross-check find stale doc references (with file and line) and undocumented additions. The model never sees raw diffs.
2. An OpenMinion analyst `Agent(output_type=AnalysisResult)` drafts structured doc edits and changelog entries.
3. An adversarial verifier `subagent()` with READ_ONLY `@tool`s confirms, downgrades or rejects every finding and every edit.
4. Python validates each edit (it must match exactly once, and only in files the findings named) and renders a `difflib` patch.
5. `apply` writes through `@tool(dangerous=True)` + `approval_callback`. You approve each exact diff, and the tool reads the file back.

## Real runs (scrubbed, committed)
- **OpenMinion `v0.1.24..dev`:** the verifier made **32 tool calls** and **rejected** two "removed" exports after finding them moved at head (a natural false positive), plus four flags that were already documented. See `examples/sample-run-openminion/`.
- **Demo repo `v1.0.0..v1.1.0`:** 5 edits drafted; 4 approved and applied with read-back, 1 denied. See `examples/sample-run-demo-repo/` (`applied.diff`, `apply-ledger.json`).

## OpenMinion building blocks
Agent and profiles · typed `output_type` · READ_ONLY `@tool` · dangerous `@tool` + `approval_callback` · `subagent()` delegation · sessions · errors and budgets. Details in `BUILDING_BLOCKS_TESTED.md`.

## Findings (15 logged, 6 upstream drafts)
`WHAT_WE_LEARNED.md` and `FINDINGS_LOG.md`. The highlights:
- 2,000-token hard cap on brain decisions (F-014)
- `output_type` doesn't enforce JSON, and the brain's own envelope leaks as the answer (F-012, F-015)
- a canned clarify returned as a successful run when `task_update` is missing (F-008)
- `subagent()` drops `agent_id` (F-003)
- router swallows `RATE_LIMITED` (F-001)

Issues: <links once filed>.

## How to run
```powershell
cd apps/releaseminion
python -m venv .venv; .\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest -q                       # 81 offline tests
.\.venv\Scripts\python -m releaseminion.demo_repo demo-repo
.\run.bat analyze v1.0.0 v1.1.0 --repo demo-repo --package-root src/acme_sdk --verify
.\run.bat apply --run-id <run_id> --repo demo-repo
```

## Checklist
- [x] Public repo + README with setup and run instructions
- [x] OpenMinion SDK workflow explained (README "Architecture")
- [x] Working example + committed real runs
- [ ] 1–5 minute demo video
- [x] `BUILDING_BLOCKS_TESTED.md`
- [x] `WHAT_WE_LEARNED.md`
- [x] `README.md`, `STATUS.md`, `RELEASE.md`, `LICENSE` (MIT), `PROJECTS.yml` entry
