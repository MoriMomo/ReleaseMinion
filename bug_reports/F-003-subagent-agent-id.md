# api: subagent(parent) drops parent.agent_id and runs as default_agent

> Draft — owner: live duplicate check, then file. Upstream issue: _#TBD_
> Adjacent to #703 / #704 (`subagent` tools), but a different parameter.

**Version:** openminion 0.1.24, `dev @ 0c99b4543` · Windows 11 · Python 3.11.9 · provider `echo`

## Reproduce
`releaseminion\scripts\bug_probes\probe_subagent_parity.py`, case A:
1. Use a config with `default_agent: "openminion"` plus a second profile
   `custom_agent`.
2. `parent = Agent(agent_id="custom_agent", config_path=...)`
3. `child = subagent(parent, tools=[...])`, then `child.run("hello")`.

## Expected
The child runs under the parent's profile (`custom_agent`), or `subagent()`
accepts `agent_id=` so the caller can choose.

## Actual
```
parent.agent_id='custom_agent', child_a.agent_id=None
child_a.run ok -> text='openminion: hello from child_a', raw.agent_id='openminion'
```
The child silently uses a different provider profile than its parent.

`subagent()` also lacks these `Agent.__init__` parameters: `agent_id`,
`config_path`, `forced_tools`, `handoffs`, `session_id`.

## Root cause
`src/openminion/api/handoff.py:299-307`: the child is created as
`Agent(instructions, output_type, runtime, model, tools, name, delegated_memory_request)`
with no `agent_id`.

## Impact
A verifier or reviewer subagent can run on a different model, provider, or
policy than its parent without any warning. This affects cost, behavior and
security posture. ReleaseMinion works around it by forcing `default_agent` to
match.

## Question
Is a fix in scope for Hackathon #5? A proposed fix: default the child's
`agent_id` to `parent.agent_id` (with an optional `agent_id=` override), plus a
regression test.
