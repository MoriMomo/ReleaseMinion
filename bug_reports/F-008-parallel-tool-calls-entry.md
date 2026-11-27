# brain: parallel tool calls in the entry response are rejected as an invalid task update and return a canned clarify as the run result

> Draft — owner: live duplicate check, then file. Upstream issue: _#TBD_
> Related: #870 (canned reply returned as a completed run, with a different trigger)

**Version:** openminion 0.1.24 (PyPI) · Windows 11 · Python 3.11.9 · provider `openai` → DeepSeek `deepseek-flash`

## Reproduce
1. `Agent(agent_id=..., output_type=SomeModel, tools=[t1, t2, t3])`, where each tool is `@tool(min_scope="READ_ONLY", idempotent=True)`.
2. Send a prompt that invites several lookups. The model answers the entry call with several parallel tool calls (here, 5 × `doc_search`).

## Expected
The tool calls run (or the entry is retried), and the turn continues to a real answer.

## Actual
Session events:
```
brain.entry.path_detected  {"path":"act","tool_call_names":["doc_search","doc_search","doc_search","doc_search","doc_search"]}
brain.task_context.rejected {"reason":"invalid_or_missing_update","status":"warning"}
brain.entry                 {"reason_code":"invalid_task_context_update","route":"respond"}
```
The run completes with `I could not safely update the task conditions. Please restate the current task and its required conditions.`
With `output_type`, this raises `AgentOutputValidationError`. Without it, the caller gets a "successful" run whose answer is the canned text.

## Root cause (observed)
`modules/brain/loop/context/task_context.py:158` (`resolve_entry_task_update`) raises `ValueError` when no `task_update` is present while a clarify or active context is pending, or when more than one call carries one. `modules/brain/loop/context/task_entry.py:154` turns that into a clarify `RespondDecision` that is delivered as the final answer.

## Impact
Any tool-using SDK `Agent` on a model that issues parallel tool calls (DeepSeek did so on the first try) can silently "succeed" with a canned clarify. Callers can't tell this from a real answer without parsing text.

## Question
Is a fix in scope for Hackathon #5? Ideas: accept the first `task_update` or synthesize a verbatim one when calls lack it, or re-prompt once instead of returning the clarify as a completed run. At minimum, surface a typed error or status so SDK callers can detect it.
