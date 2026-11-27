# Drift report: `v1.0.0` → `v1.1.0`

Run `20261127T104641Z-7190` · head commit `67b4ac533941`

| ID | Surface | Change | Symbol | Doc status | Severity | Verifier | Edits |
|---|---|---|---|---|---|---|---|
| F01 | public_export | removed | `connect_legacy` | stale_doc_ref | high | CONFIRMED: README and guide still instruct users to use the removed public export connect_legacy, so user-facing docs are stale. | 3 |
| F02 | public_export | added | `stream_events` | undocumented_surface | medium | CONFIRMED: stream_events is a new public export yet the API doc omits it, a genuine user-facing documentation gap. | 1 |
| F03 | cli_flag | removed | `--timeout` | stale_doc_ref | high | CONFIRMED: docs/cli.md still shows the removed --timeout flag in a user-facing CLI example. | 1 |
| F04 | cli_flag | added | `--timeout-seconds` | undocumented_surface | medium | CONFIRMED: The new --timeout-seconds CLI flag is user-facing but absent from the CLI docs. | 0 |
