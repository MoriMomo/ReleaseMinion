# Phase 1 Findings Log

Date: 2026-11-22
Workspace: `d:\pasti_berhasil\codee\Kuliah\Lombadll\Lomba\cortensor`
Host: Windows (Python 3.11.9, uv 0.10.6)

## 1. Environment Isolation Verification

| Checkout / Project | Branch / Version | `.venv` Path | Is Symlink / ReparsePoint | `openminion.__file__` Parent | `openminion.__version__` |
| --- | --- | --- | --- | --- | --- |
| `openminion-dev` | `dev` @ `ab5d1827c` | `openminion-dev\.venv` | `Directory` (non-symlink) | `openminion-dev\src\openminion` (editable `.[dev]`) | `0.1.24` |
| `releaseminion` | `0.1.0` | `releaseminion\.venv` | `Directory` (non-symlink) | `releaseminion\.venv\Lib\site-packages\openminion` (PyPI wheel) | `0.1.24` |

`pre-commit` hooks (`pre-commit`, `commit-msg`) installed cleanly in `openminion-dev`.

## 2. Offline Echo Smoke Flow (`openminion-dev`)

Isolated runtime root: `releaseminion\.openminion-smoke` (`OPENMINION_HOME` and `OPENMINION_DATA_ROOT`).

| Command | Exit | Result | Notes |
| --- | --- | --- | --- |
| `openminion config init --provider echo` | `0` | Pass | Created `.openminion\agents.json` (profile `openminion`, provider `echo`) and `state\openminion.db` |
| `openminion setup --list-providers --json` | `0` | Pass | Lists presets incl. `cortensor-portal` (`https://api.cortensor.app/v1`, `oss-20b`), `cortensor-router` (`http://127.0.0.1:8080/api/v2/completions`, `gpt-oss-20b`), `gemini`, `ollama` |
| `openminion status readiness` | `0` | Pass | `overall=demo checks=8 blocked=0` (`provider: demo`, `channels: ready`, `policy: ready`) |
| `openminion doctor --check-turn --json` | `0` | Pass | `status=ok`, `ok=true`, `counts: {fail: 0, ok: 20, warn: 6}`. Writes ~35 `INFO openminion.modules.tool.bootstrap` lines to stderr before JSON on stdout |
| `openminion doctor` | `1` | Fail | `doctor: FAIL (ok=19 warn=6 fail=2)` due to `supervision.daemon.primary` and `supervision.cron_scheduler.primary` (`stale_heartbeat_failed`); also emits POSIX `chmod 750`/`640` warnings on Windows |
| `openminion verify smoke` | `1` | Fail | `doctor => fail`, `protocol => ok`, `agent-check => ok` |
| `openminion run "hello"` | `0` | Pass | Output: `openminion: hello` |
| `openminion tools list` | `0` | Pass | Printed full JSON catalog with parameter schemas (~486 KB) |
| `openminion agent ls` | `0` | Pass | Empty table (no running daemon agents) |
| `openminion agent status --agent-id default` | `0` | Pass (suspect) | Printed `Agent ID: default`, `Status: stopped` even though `default` is not in `agents.json` |

## 3. Official SDK Examples Sweep (`examples/sdk/`) Under Offline `echo`

Run against `openminion-dev` (`dev @ ab5d1827c`) with `echo` config in `releaseminion\.openminion-smoke`:

| # | Script & Flags | Exit | Time (ms) | Outcome Under `echo` | Observations |
| --- | --- | --- | --- | --- | --- |
| 1a | `tool_agent.py` (forced `lookup_order`) | `0` | 11,963 | Returns `openminion: Check order A-104` | `echo` echoes user text and does not invoke `lookup_order` despite `forced_tools=["lookup_order"]` |
| 1b | `tool_agent.py --model-choice` | `0` | 11,253 | Returns `openminion: Check order A-104` | Same echo behavior |
| 2 | `structured_output.py` | `2` | 9,844 | `AgentOutputValidationError` | Expected under `echo`: raw echo text fails Pydantic `Review` validation (`invalid model output: openminion: Approve a demo with passing tests.`) |
| 3 | `sessions.py` | `0` | 9,339 | Returns echoed text with distinct `session_id`s | Verifies `sdk-shared-session` and `sdk-isolated-session` routing |
| 4 | `streaming_progress.py` | `0` | 10,479 | Prints `final: openminion: Explain MCP briefly.` | Zero `[progress]`/`[delta]` callbacks printed under `echo` |
| 5a | `submitted_stream.py --config ... --approval deny --timeout 30` | `0` | 11,187 | Streams `[status]`, `[final_text]`, `[status]`; `final: openminion: Explain MCP briefly.` | No approval chunk emitted under `echo`; `tool.bootstrap` INFO logs go to stderr |
| 5b | `submitted_stream.py --config ... --approval allow_once --timeout 30` | `0` | 9,914 | Identical stream sequence and final text | Same as 5a |
| 6a | `delegation.py --mode subagent` | `0` | 8,845 | Returns `openminion: Review this launch plan.` | `subagent()` executes cleanly offline |
| 6b | `delegation.py --mode handoff --approval pause` | `0` | 11,280 | Returns `openminion: Review this launch plan.` | `echo` ignores `forced_tools=["transfer_to_researcher"]`, so handoff tool never fires and pause prompt is not triggered |
| 6c | `delegation.py --mode handoff --approval allow_once` | `0` | 8,240 | Returns `openminion: Review this launch plan.` | Same as 6b |
| 6d | `delegation.py --mode handoff --approval deny` | `0` | 7,663 | Returns `openminion: Review this launch plan.` | Same as 6b |
| 7 | `application_runtime.py --config ...` | `0` | 9,309 | Prints `openminion: Explain MCP briefly.` | `APIRuntime.from_config_path` + `runtime.close()` works cleanly |
| 8a | `provider_switching.py --config ... --agent default` | `1` | 10,219 | Crashes with `UnknownProfileError` | `Unknown agent profile 'default'. Valid profiles: 'openminion'.` (`examples/providers/README.md` documents `--agent default`) |
| 8b | `provider_switching.py --config ... --agent openminion` | `0` | — | Prints `agent=openminion session=...` | Succeeds once profile matches `config init` output |
| 9 | `error_handling.py` | `2` | 8,533 | Catches `AgentOutputValidationError` | Expected under `echo`; exits `2` cleanly |

## 4. Candidate Leads for Phase 2 Bug-Hunting Sprint

1. **`doctor` vs `doctor --check-turn` vs `verify smoke` contradiction**: `openminion doctor --check-turn --json` reports `ok: true` (`fail: 0`), while `openminion doctor` and `openminion verify smoke` immediately fail (`fail=2`) on `supervision.daemon.primary` and `supervision.cron_scheduler.primary` (`stale_heartbeat_failed`) on a fresh `echo` workspace.
2. **Profile mismatch across docs and CLI**: `config init` writes `agents.openminion`, `agent status --agent-id default` exits `0` claiming `Status: stopped` for non-existent `default`, while `provider_switching.py --agent default` (per `examples/providers/README.md`) raises `UnknownProfileError`.
3. **Windows permission warnings**: `doctor` flags NTFS files (`agents.json`, `state`, `memory`) as world-writable and suggests POSIX `chmod 750`/`640`.
4. **Phase 2 core targets to probe next**:
   - Sibling operator CLIs (`skillctl`, `retrievectl`, `a2actl`, `openminiond`) against standard initialized config layout.
   - Localhost Portal/Router HTTP error stub (`402`, `429 Retry-After`, `422` without `X-Request-ID`, `502 router_v4_correlation_mismatch`, tool-unsupported `400`).
   - `subagent()` and `Handoff` kwarg parity against `Agent.__init__`.

## 5. Live Model Behavior: DeepSeek (main model)

Date: 2026-11-23. Replaces the Phase 1 `echo` stub with a real provider.

### Configuration

Runtime root `releaseminion\.openminion-runtime`. Main profile `releaseminion` routes through
the OpenMinion `openai`-compatible provider implementation (DeepSeek exposes an OpenAI-style API):

| Field | Value |
| --- | --- |
| Profile | `releaseminion` (`default_agent`) |
| Provider impl | `openai` (compatible transport) |
| `base_url` | `https://api.deepseek.com/v1` |
| `model` | `deepseek-flash` |
| `api_key_env` | `DEEPSEEK_API_KEY` (from gitignored `.env`) |

A second profile `releaseminion-cortensor` (`cortensor-portal` / `oss-20b`, `https://api.cortensor.app/v1`)
is wired but inert until `CORTENSOR_API_KEY` is granted. Per the Hackathon #5 note, Portal/Gemma4 is
optional and unpenalized, so DeepSeek is the reported main model.

### Endpoint identity (verified, not self-reported)

A direct `GET https://api.deepseek.com/v1/models` with the configured key returned `deepseek-flash`
and `deepseek-v4-pro`. This matters because an in-agent "who are you" prompt answered *"I'm Claude,
made by Anthropic"* — a model self-identification hallucination. Endpoint identity must be confirmed
from the `/models` API, never from the model's own claim.

### Tool use

Exercised with `examples/sdk/tool_agent.py` (a `READ_ONLY` `lookup_order` tool):

| Mode | Outcome | Wall-clock |
| --- | --- | --- |
| `--model-choice` (model decides) | Did NOT call the tool; returned a grounding/freshness disclaimer asking for "live data" | ~21.5 s |
| forced (`forced_tools=["lookup_order"]`) | Called the tool, answered correctly: "Order A-104 is currently marked as ready." | ~15.9 s |

Behavior finding: under `deepseek-flash`, the model is conservative about autonomous tool calls. Left
to decide, it preferred to decline and ask for live data rather than invoke an available local tool.
Forcing the tool makes the call fire reliably and the result is incorporated correctly. For
ReleaseMinion this argues for `forced_tools` (or an explicit tool-required policy) on the deterministic
collector steps rather than relying on the model to choose to call them.

### Latency (wall-clock, includes ~2-3 s CLI runtime bootstrap per invocation)

Three single-turn `openminion run` calls:

| Sample | Prompt | ms |
| --- | --- | --- |
| 1 | one-word reply | 7,924 |
| 2 | one-sentence definition | 10,006 |
| 3 | short bulleted list | 17,924 |

min 7,924 / max 17,924 / avg 11,951 (n=3). Latency scales with output length as expected. These are
end-to-end wall-clock numbers (process start + bootstrap + network + generation), not server-side
token latency; a persistent daemon would remove the per-call bootstrap overhead.

### Reliability

5/5 live invocations this session returned valid output with exit 0 and no provider errors, retries,
or timeouts (2 tool-agent runs + 3 latency samples, plus 2 earlier confirmation runs). No rate-limit
(429) or auth (401) responses observed at this low request volume. Sample size is small; this is a
smoke-level reliability read, not a load test.

### Honest limits

- n is small (single-digit calls); treat latency and reliability as indicative, not benchmarked.
- All runs used default temperature 0.2 and the `openai` compatible transport, not a DeepSeek-native client.
- The "I'm Claude" self-ID is a known class of hallucination and does not indicate wrong routing — routing was verified via `/models`.

### Live verification check (2026-11-23, CLI + SDK `output_type`)

- `openminion setup --provider deepseek --model deepseek-chat --no-chat --check-provider` verified connection in 1.6 s (`exit=0`). Note: running `setup` without `--agent releaseminion` added an `openminion` profile and switched `default_agent`, which caused `openminion run` (default session `cli-run`) to exit `2` with `Session 'cli-run' belongs to agent 'releaseminion', not 'openminion'` until `default_agent` was restored to `releaseminion`.
- `openminion status readiness` reported `provider: ready`, `channels: ready`, `policy: ready` (`overall=degraded`, `blocked=0`, `exit=0`).
- `openminion run "Reply with exactly: DEEPSEEK_OK"` returned `releaseminion: DEEPSEEK_OK` (`exit=0`).
- Python SDK check (`Agent(agent_id="releaseminion", tools=[ping_repo], forced_tools=["ping_repo"], output_type=PingResult, session_id="deepseek-sdk-verify")`) returned valid Pydantic JSON `{"status":"ok","source":"openminion"}` (`exit=0`).

## 6. Phase 2 Surgical Bug-Hunting Sprint (`dev @ 4bdc03a5a`)

Date: 2026-11-25
Target checkout: `openminion-dev` (`dev @ 4bdc03a5a`, `openminion 0.1.24`, Windows, Python 3.11.9)

### [F-001] `cortensor-router` Completion Mode Swallows `RATE_LIMITED` (`429`) and Strips Error Metadata

- **Date / Commit SHA:** 2026-11-25 / `4bdc03a5a` (`openminion 0.1.24-dev`)
- **Building Block:** Providers (`cortensor-router` / `CortensorProvider`)
- **Environment:** Windows, Python 3.11.9, localhost HTTP stub
- **Command / Repro Script:** `scripts/bug_probes/stub_cortensor_gateway.py` (`router-test | rate_limit_429_http_date`, `router-test | portal_envelope_502`, `router-test | payment_402`)
- **Expected:** HTTP `429` raises `ProviderError(code="RATE_LIMITED", details={"status_code": 429, "retry_after": ..., "reason_code": "provider_rate_limited"})` without blind retries; HTTP `502`/`402` preserves `status_code`, `upstream_code`, and `request_id` in `details`.
- **Actual:** `src/openminion/modules/llm/providers/cortensor/adapter.py:345-355` (`_complete_via_completion_mode`) only re-raises `AUTH_ERROR` and `INVALID_ARGUMENT`, swallowing `RATE_LIMITED`, `TIMEOUT`, and `PROVIDER_ERROR` into `failures` and raising `LLMCtlError("PROVIDER_ERROR", "Cortensor request failed: ...")` with `details={'reason_code': 'provider_error'}` (`status_code`, `upstream_code`, `request_id`, and `retry_after` stripped). On HTTP `429`, `_post_with_retries` (`adapter.py:386-392`) also ignores `Retry-After` and makes `3` requests before failing. By contrast, `cortensor-portal` returned `code='RATE_LIMITED'`, `reqs=1`, and full `details`.
- **Workaround in ReleaseMinion:** Inspect `ProviderError.message` substrings in addition to `code`, and prefer `cortensor-portal` over `cortensor-router`.
- **Candidate for Upstream Issue?** Yes (high-priority Cortensor-relevant bug; check live GitHub issues first).

### [F-002] `Agent(agent_id=...)` Crashes Without `default_agent` in Multi-Agent Configs

- **Date / Commit SHA:** 2026-11-25 / `4bdc03a5a` (`openminion 0.1.24-dev`)
- **Building Block:** Agent Execution & Config
- **Environment:** Windows, Python 3.11.9, provider=`echo`
- **Command / Repro Script:** `scripts/bug_probes/probe_subagent_parity.py` (`Case B2: multi-agent no default_agent + explicit agent_id`)
- **Expected:** Passing an explicit `agent_id="custom_agent"` to `Agent(config_path=..., agent_id="custom_agent")` succeeds even if `default_agent` is omitted in a multi-agent `agents.json`.
- **Actual:** Crashes with `UnknownProfileError: multi-agent config requires explicit 'default_agent' naming one of: 'custom_agent', 'openminion'.` because `src/openminion/api/core/infrastructure.py:165` unconditionally calls `resolve_default_agent_id(base_config)` inside `on_before_activate`.
- **Workaround in ReleaseMinion:** Always set `default_agent` in multi-agent `agents.json` files.
- **Candidate for Upstream Issue?** Yes (check live GitHub issues first).

### [F-003] `subagent(parent)` Silently Drops `parent.agent_id` and Runs as `default_agent`

- **Date / Commit SHA:** 2026-11-25 / `4bdc03a5a` (`openminion 0.1.24-dev`)
- **Building Block:** Subagents (`subagent()`)
- **Environment:** Windows, Python 3.11.9, provider=`echo`
- **Command / Repro Script:** `scripts/bug_probes/probe_subagent_parity.py` (`Case A: parent agent_id propagation`)
- **Expected:** `subagent(parent)` inherits `parent.agent_id` (unless overridden) or accepts `agent_id=`, so a verifier subagent runs against the same provider profile as its parent.
- **Actual:** `src/openminion/api/handoff.py:299-307` creates `Agent(..., runtime=runtime, model=model, ...)` with `agent_id=None`. When `parent` had `agent_id="custom_agent"` while `default_agent="openminion"`, `child_a.run()` executed under `openminion` (`raw.agent_id='openminion'`) instead of `custom_agent`. Also confirmed `Agent.__init__` params missing from `subagent()`: `agent_id`, `config_path`, `forced_tools`, `handoffs`, `session_id`.
- **Workaround in ReleaseMinion:** Rely on `default_agent` matching the active profile or resolve `model` explicitly when invoking `subagent()` on non-default profiles.
- **Candidate for Upstream Issue?** Yes (check live GitHub issues first — adjacent to `#703`).

### [F-004] Explicit Missing `--config` Silently Succeeds (`rc=0`) in `skillctl`, `retrievectl`, and `a2actl`

- **Date / Commit SHA:** 2026-11-25 / `4bdc03a5a` (`openminion 0.1.24-dev`)
- **Building Block:** CLI (`skillctl`, `retrievectl`, `a2actl`)
- **Environment:** Windows, Python 3.11.9, provider=`echo`
- **Command / Repro Script:** `scripts/bug_probes/probe_clis.py` (`skillctl --config missing.json list`, `retrievectl --config missing.json status`, `a2actl --config missing.json agents list`)
- **Expected:** Passing an explicit nonexistent `--config` path fails non-zero with a clear missing-config error (as `memctl` and `opsctl` do).
- **Actual:** All three return `rc=0` with default integrated output. Root causes observed: `src/openminion/modules/retrieve/config.py:181-188` silently assigns `payload = {}` when an explicit path doesn't exist; `src/openminion/modules/skill/config.py:123-135` returns default `SkillConfig(...)` when `not cfg_path.exists()` (and `skill/cli.py` sets `default=DEFAULT_CONFIG_FILENAME`, conflating omitted vs explicit `--config`).
- **Workaround in ReleaseMinion:** Check config file existence in Python before calling sibling CLIs.
- **Candidate for Upstream Issue?** Yes (clean, tiny repro; check live GitHub issues first — adjacent to `#805`).

### [F-005] `openminion agent status` Crashes with `OperationalError: no such table: daemon_registry` on Fresh Workspace

- **Date / Commit SHA:** 2026-11-25 / `4bdc03a5a` (`openminion 0.1.24-dev`)
- **Building Block:** CLI (`openminion agent status`)
- **Environment:** Windows, Python 3.11.9, fresh `config init --provider echo`
- **Command / Repro Script:** `openminion agent status --agent-id does-not-exist` immediately after `openminion config init --provider echo --force`
- **Expected:** Reports `stopped` / unknown agent cleanly without an internal SQLite error.
- **Actual:** Exits `1` with `openminion: internal error: OperationalError: no such table: daemon_registry`.
- **Workaround in ReleaseMinion:** Run `doctor` / a turn before querying `agent status`.
- **Candidate for Upstream Issue?** Yes (check live GitHub issues first).

### [F-006] `provider_switching.py --agent default` Docs/Example Mismatch + `agent status --agent-id default`

- **Date / Commit SHA:** 2026-11-25 / `4bdc03a5a` (`openminion 0.1.24-dev`)
- **Building Block:** CLI & Docs Alignment
- **Environment:** Windows, Python 3.11.9, provider=`echo`
- **Command / Repro Script:** `scripts/bug_probes/probe_clis.py` (`provider_switching_default`, `agent_status_default`)
- **Expected:** Example documented in `examples/providers/README.md` (`--agent default`) works after `config init`, or docs specify `--agent openminion`.
- **Actual:** `config init` creates profile `'openminion'` (not `'default'`), so `provider_switching.py --agent default` raises `UnknownProfileError`, whereas `openminion agent status --agent-id default` exits `0` reporting `Status: stopped`.
- **Workaround in ReleaseMinion:** Always use explicit profile names (`releaseminion` / `openminion`).
- **Candidate for Upstream Issue?** Docs/UX note (low priority vs `[F-001]`–`[F-005]`).

### [F-007] Non-Bug Parity & Windows Checks That Passed on `dev @ 4bdc03a5a`

- `verify smoke` (before and after `run hello`), `doctor --json` (`ok: true`), and `doctor --check-turn --json` (`ok: true`) all exited `0` in clean temp `--config` runs on `4bdc03a5a` (Phase 1's `stale_heartbeat_failed` did not reproduce in a fresh `--config` temp run, though Windows `chmod 750`/`640` filesystem warnings still emit).
- `cortensor-portal` error stub (`502` envelope, `502 router_v4_correlation_mismatch`, `422` missing `X-Request-ID`, `402`, `429` int & HTTP-date, `400` tool rejection) handled all failures with `reqs=1` and preserved `upstream_code`, `request_id`, and `retry_after`. (Only `non_sse_json_on_stream` on `run_stream()` triggered `reqs=3`.)
- `subagent()` `output_type`, `approval_callback`, delegated `MemoryNamespace` read, nested `subagent`, child tool isolation (no registry leak), and immediate Windows `TemporaryDirectory.cleanup()` (no locked SQLite handles) all passed cleanly.

### Re-verification on `dev @ 0c99b4543` (2026-11-27, 24 commits after `4bdc03a5a`)

- **[F-001]** Reproduces. Router 429 → `PROVIDER_ERROR`, `reqs=3`, `details={'reason_code': 'provider_error'}`. Portal is still correct. Draft: `bug_reports/F-001-router-rate-limit.md`.
- **[F-002]** Reproduces (probe case B2, `UnknownProfileError`). Draft: `bug_reports/F-002-default-agent.md`.
- **[F-003]** Reproduces (probe case A, child `raw.agent_id='openminion'`). Draft: `bug_reports/F-003-subagent-agent-id.md`.
- **[F-004]** Reproduces. `skillctl --config <missing> list`, `retrievectl --config <missing> status` and `a2actl --config <missing> agents list` all exit `rc=0`. Draft: `bug_reports/F-004-missing-config.md`.
- **[F-005]** Reproduces (`agent status --agent-id does-not-exist` right after `config init` → `OperationalError: no such table: daemon_registry`, `rc=1`). Draft: `bug_reports/F-005-daemon-registry.md`.
- **Probe note:** `probe_clis.py` crashes with `UnicodeEncodeError` on a cp1252 console unless `PYTHONIOENCODING=utf-8` is set. Its `a2actl` case uses an invalid `status` subcommand, so F-004's `a2actl` part was re-checked by hand.

## 7. Findings from building `analyze` (live DeepSeek, `openminion==0.1.24`, 2026-11-27)

### [F-008] Parallel tool calls in the entry response → canned "could not safely update the task conditions" reply returned as a completed run
- **Building Block:** Tools + Agent execution (brain entry task-context)
- **Environment:** Windows, Python 3.11.9, provider `openai` (DeepSeek `deepseek-flash`), `Agent(output_type=AnalysisResult, tools=[3 READ_ONLY @tool])`
- **Observed:** On the first (entry) LLM call, DeepSeek returned `finish_reason=tool_calls` with 5 parallel `doc_search` calls. The session events show `brain.entry.path_detected {tool_call_names: [doc_search x5]}`, then `brain.task_context.rejected {reason: invalid_or_missing_update}`, then route `respond`. The run completed with the text `releaseminion: I could not safely update the task conditions. Please restate the current task and its required conditions.` With `output_type`, this surfaces as `AgentOutputValidationError`. Without it, callers get a "successful" run whose answer is a canned clarify.
- **Root cause (observed):** `modules/brain/loop/context/task_context.py:158` `resolve_entry_task_update` raises when there is no `task_update` while a clarify or active task context is pending, or when more than one tool call carries `task_update`. `task_entry.py:154` maps that `ValueError` to a clarify `RespondDecision`.
- **Related:** #870 (canned reply returned as a completed run, with a different trigger).
- **Workaround in ReleaseMinion:** the analyst runs tool-free on prefetched, bounded evidence. The verifier keeps tools, with one tool-free fallback that is recorded in `telemetry.verifier_mode`. The applier falls back to calling the same approval callback and tool directly (`mode: agent+direct_fallback`).
- **Candidate for Upstream Issue?** Yes (draft: `bug_reports/F-008-parallel-tool-calls-entry.md`).

### [F-009] Tool-mode `subagent()` hits "task, messages and tool schemas exceed the remaining token budget" on a ~9 KB prompt
- **Building Block:** Subagents (`subagent(parent, tools=..., output_type=...)`)
- **Observed:** The verifier subagent with 3 tools and a prompt of about 8.4 KB of evidence plus edits returned the canned `task_context_budget_exceeded` clarify (`releaseminion: The task, messages and tool schemas exceed the remaining token budget...`). The same prompt without tools succeeded (18.7k input tokens). The parent analyst run on the same data succeeded.
- **Workaround in ReleaseMinion:** the tool-mode verifier gets a lean prompt without the prefetched evidence.
- **Candidate for Upstream Issue?** Maybe. The child's token budget isn't configurable through `subagent()`, and the error doesn't say what the budget is.

### [F-010] Hidden helper model calls per `Agent.run()`
- **Observed:** a single analyst `Agent.run()` reported `llm_calls: 2` in stats, and the session events also show `reflect` (2989 in / 3876 out tokens), `auto_fact_extraction` and `freshness_classify` calls around the entry call. A verifier fallback run reported `llm_calls: 3`. So the cost of one "agent run" is several model calls, which makes per-run budgeting by run count imprecise. ReleaseMinion measures this in `telemetry.json` and documents that `--max-model-requests` caps agent runs, not model calls.

### [F-011] SDK request budget: no per-run model-call cap on `Agent`; tool-call cap exists only in config
- `Agent.__init__` / `run()` take no request or tool-call limit. `security.tool_policy.max_calls_per_run` (default 160) and `max_calls_per_tool` (default 80) exist only in `agents.json`. ReleaseMinion sets them to 24 and 12 in its runtime config.

### [F-012] `output_type` does not enforce a JSON reply; DeepSeek answered with a Markdown table
- **Building Block:** Typed outputs (`Agent(output_type=AnalysisResult)`)
- **Observed:** with the schema described in `instructions`, DeepSeek returned a well-reasoned analysis as a Markdown table, prefixed with `releaseminion:` (compare #567). The SDK raised `AgentOutputValidationError` with the table as `raw_text`. Separately, when every list field had a default, a reply with the wrong keys validated as an **empty** result (silent failure). That one is a ReleaseMinion bug, now fixed by making the fields required.
- **Workaround in ReleaseMinion:** every prompt ends with a JSON-only line, plus one in-session "restate as JSON" repair run (`telemetry.runs[].name == "analyst_json_repair"`).
- **Product feedback:** a provider-level JSON / structured-output mode, or a schema hint injected by the SDK when `output_type` is set, would remove this class of failure.

### [F-013] Session history does not carry a large first-turn payload into the next turn
- **Observed:** a second `Agent.run()` in the same `session_id` ("restate your previous answer as JSON") was answered with: "The finding items were not present in this turn — only the instruction wrapper arrived". Context compaction or summarization drops the ~9 KB first message.
- **Workaround:** repair prompts are self-contained (they re-send the items plus the prose answer).

### [F-014] Brain decision calls are hard-capped at 2000 output tokens
- **Observed:** `llm.call.completed {purpose: entry, finish_reason: length, configured_output_limit: 2000, output_tokens: 4096}`, followed by `brain.entry {reason_code: llm_empty_response}`. The run returned "I hit an internal decision error before I could continue safely on this turn."
- **Root cause:** `modules/brain/loop/orchestration.py:577`, `budget_max_tokens = min(2000, state.budgets_remaining.tokens)`. This can't be configured from `Agent` or `agents.json`. DeepSeek's reasoning tokens count against it.
- **Workaround:** ReleaseMinion analyzes and verifies in batches of 4 items.
- **Candidate for Upstream Issue?** Yes. Structured-output agents need a configurable output budget, and truncation should surface as a typed error rather than a canned "internal decision error".

### [F-015] Internal brain `respond` tool-call envelope leaks into the final answer text
- **Building Block:** Agent execution / typed outputs
- **Observed:** a run's final text (`AgentOutputValidationError.raw_text`) was `releaseminion: {"tool_calls":[{"name":"respond","arguments":{"answer":"<the real JSON as a string>","freshness":{...},"task_update":{"operation":"start",...}}}]}`. The user-facing answer is double-encoded inside the brain's own decision protocol, and the outer object was not even valid JSON.
- **Workaround in ReleaseMinion:** `salvage.py` unwraps the envelope, or the bare `arguments` object, and maps the alias keys (`doc_edits`, `path`).
- **Candidate for Upstream Issue?** Yes. The brain should never deliver its own tool-call envelope as the answer.
