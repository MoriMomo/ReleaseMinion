# Release history

## v0.1.0 — 2026-12 (Cortensor Hackathon #5)

- `collect` / `drift`: deterministic public-surface snapshot and drift between two git refs (offline).
- `verdict`: typed `go` / `caution` / `no-go` readiness verdict with an optional subagent note.
- `analyze`:
  - code-vs-docs cross-check with file and line locations
  - an analyst `Agent` that drafts structured doc edits and changelog entries
  - a verifier `subagent()` that confirms, downgrades or rejects each finding and edit
  - deterministic exactly-once validation and a `difflib` patch
  - run artifacts and telemetry
- `apply`: `@tool(dangerous=True)` + `approval_callback` with a per-edit diff approval and a disk read-back.
- Offline pytest suite. Upstream bug drafts F-001…F-008.
