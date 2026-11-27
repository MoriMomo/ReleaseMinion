# llm: cortensor-router completion mode swallows RATE_LIMITED and strips error metadata

> Draft — owner: live duplicate check, then file. Upstream issue: _#TBD_
> Related (Retry-After, not duplicated here): #717, #759

**Version:** openminion 0.1.24, `dev @ 0c99b4543` · Windows 11 · Python 3.11.9

## Summary
In the `cortensor-router` provider (completion mode), every upstream failure
except `AUTH_ERROR` / `INVALID_ARGUMENT` is collapsed into a generic
`PROVIDER_ERROR`. The response's `status_code`, `upstream_code`, `request_id` and
`retry_after` are dropped. An HTTP 429 is retried 3 times and then reported as
`PROVIDER_ERROR`, not `RATE_LIMITED`.

`cortensor-portal`, pointed at the same stub, behaves correctly: it raises
`RATE_LIMITED` after 1 request, with full details.

## Reproduce (offline, localhost stub, no real key)
```
openminion-dev\.venv\Scripts\python.exe releaseminion\scripts\bug_probes\stub_cortensor_gateway.py
```

## Expected
`router-test | rate_limit_429_http_date` raises
`ProviderError(code="RATE_LIMITED", details={"status_code": 429, "retry_after": ..., "reason_code": "provider_rate_limited"})`
after 1 request, matching `cortensor-portal`. For 502 and 402, `details` keeps
`status_code`, `upstream_code` and `request_id`.

## Actual
```
[router-test | rate_limit_429_http_date] ProviderError reqs=3 code='PROVIDER_ERROR'
  msg='... Cortensor request failed: session_id=1: cortensor rate limited: Too many requests ...'
  details={'reason_code': 'provider_error'}
[router-test | portal_envelope_502] ProviderError reqs=1 code='PROVIDER_ERROR' details={'reason_code': 'provider_error'}
[router-test | payment_402]         ProviderError reqs=1 code='PROVIDER_ERROR' details={'reason_code': 'provider_error'}
[portal-test | rate_limit_429_http_date] ProviderError reqs=1 code='RATE_LIMITED'
  details={'status_code': 429, 'upstream_code': 'rate_limit_exceeded', 'retry_after': '...', ...}
```

## Root cause
`src/openminion/modules/llm/providers/cortensor/adapter.py:345-355`
(`_complete_via_completion_mode`): on `LLMCtlError`, only `AUTH_ERROR` and
`INVALID_ARGUMENT` are re-raised. Everything else is appended as a message string
to `failures`, and the function ends with a fresh
`LLMCtlError("PROVIDER_ERROR", "Cortensor request failed: ...")` that has no
details.

## Impact
Callers can't tell a rate limit from an outage on the router path. They can't
back off correctly, and the request id needed for support is lost. Portal and
router disagree on error contracts for the same upstream response.

## Question
Is a fix in scope for Hackathon #5? A proposed fix: re-raise `RATE_LIMITED`
(and keep the last error's `details`) instead of collapsing it, plus a stub
regression test.
