# api: Agent(agent_id=...) crashes when a multi-agent config has no default_agent

> Draft — owner: live duplicate check, then file. Upstream issue: _#TBD_
> Not the same as #874 (that one is `default_channel`).

**Version:** openminion 0.1.24, `dev @ 0c99b4543` · Windows 11 · Python 3.11.9 · provider `echo`

## Reproduce
`releaseminion\scripts\bug_probes\probe_subagent_parity.py`, case B2. Minimal setup:
1. Write an `agents.json` with two agents (`custom_agent`, `openminion`), both
   `provider: echo`, and **no** `default_agent`.
2. Run `Agent(config_path=<that file>, agent_id="custom_agent").run("hello")`.

## Expected
The run succeeds as `custom_agent`. The caller named the agent explicitly, so no
default is needed.

## Actual
```
UnknownProfileError: multi-agent config requires explicit 'default_agent' naming one of: 'custom_agent', 'openminion'.
```
The single-agent variant without `default_agent` (case B) works.

## Root cause
`src/openminion/api/core/infrastructure.py:165`: the
`on_before_activate` hook always calls `resolve_default_agent_id(base_config)`,
even when the runtime was built for an explicit `agent_id`.

## Impact
SDK users with multi-agent configs must add a `default_agent` they don't use,
or the explicit `agent_id` argument is unusable.

## Question
Is a fix in scope for Hackathon #5? A proposed fix: pass the explicit
`agent_id` through to the plugin-activation policy when one is given.
