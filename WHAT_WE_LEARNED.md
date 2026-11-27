# What We Learned — actionable feedback for OpenMinion

These come from building one real workflow (code → docs drift → verified fix → approved write) on `openminion==0.1.24` with a reasoning model (DeepSeek). Each item links to a reproducible entry in `FINDINGS_LOG.md`.

## 1. Structured output is the weakest link (highest impact)
- **Brain decision output is capped at 2,000 tokens** (`brain/loop/orchestration.py:577`, F-014). A reasoning model plus a modest JSON answer hits `finish_reason=length`, and the caller gets "I hit an internal decision error".
  - *Ask:* make it configurable per `Agent`, and surface truncation as a typed error.
- **`output_type` doesn't constrain the reply** (F-012). We received Markdown tables, alternate JSON shapes, and once the brain's internal `respond` tool-call envelope as the "answer" (F-015).
  - *Ask:* use the provider's JSON or structured-output mode when `output_type` is set, inject the schema automatically, and never deliver the brain's own envelope as text.
- *Our workaround:* `salvage.py`, a deterministic mapping of the observed shapes onto the schema, plus a self-contained "restate as JSON" repair run. That's real engineering every SDK user would have to repeat.

## 2. Canned clarify replies look like successful runs
- **What happens:** the entry task-context protocol rejects a model response that lacks `task_update`. That covers a first response made of parallel tool calls, or a second turn in an active session. The run then *completes* with "I could not safely update the task conditions…" (F-008, related #870).
- **Impact:** with `output_type` it becomes a schema error; without it, callers can't tell this from a real answer.
- *Ask:* return a typed status or error. Accept the first `task_update` or synthesize a verbatim one, instead of answering with a canned clarify.

## 3. Cost is invisible from `Agent`
- **What happens:** a single `Agent.run()` made 2–10 model calls (`reflect`, fact extraction, `freshness_classify`, `act`, `judge`) (F-010). There's no per-run request cap on `Agent`; the tool-call cap lives only in `agents.json` (F-011).
- *Ask:* add `Agent(max_model_calls=...)`, and put a clear per-run cost breakdown in `AgentRunResult.stats`. The stats are good; tokens per purpose would be better.

## 4. `subagent()` parity gaps
- **`agent_id` is silently dropped**, so a verifier may run on a different model than its parent (F-003).
- **The child's context budget isn't configurable,** and overflow comes back as a canned clarify (F-009).

## 5. What worked well (keep it)
- `@tool(min_scope="READ_ONLY", idempotent=True)` with closures was easy, and the verifier subagent used the tools well: 32 calls, with evidence-based rejections.
- `@tool(dangerous=True)` + `approval_callback(tool_name, args, approval_id)` is a clean, testable human-approval seam.
- `sessions.db` events (`brain.entry`, `llm.call.completed` with `finish_reason`, `brain.task_context.rejected`) made every failure above diagnosable. That observability is excellent.
- Portal error contracts are correct and consistent (request id, `upstream_code`, `retry_after`). The router path isn't (F-001).

## 6. Observation about OpenMinion's own docs
- **No stale references anywhere.** Across every tag pair from `v0.0.10` to `dev`, none of the 79 removed symbols we checked is mentioned in the head docs. The maintainers' public-surface validators work.
- **What ReleaseMinion still found:** undocumented additions, and "removed" helpers that only moved modules, which the verifier correctly rejected.
- **The demo repo:** the `apply` demo uses a generated, clearly labeled demo repo, because OpenMinion gave us nothing stale to fix.

## Upstream reports
Drafts in `bug_reports/`: F-001 (router swallows `RATE_LIMITED`), F-002 (`default_agent` crash), F-003 (`subagent` drops `agent_id`), F-004 (explicit missing `--config` exits 0), F-005 (`daemon_registry` crash), F-008 (canned clarify on missing `task_update`). Issue links are added once they're filed.
