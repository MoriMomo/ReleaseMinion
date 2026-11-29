# Release history

## v0.2.0 — 2026-11-29

- `releaseminion setup` configures the provider (DeepSeek, OpenAI, Groq or any OpenAI-compatible endpoint) and the key once, in `~/.releaseminion/`. It creates the OpenMinion profile for you.
- `releaseminion check` is the one command to use:
  - auto-detects the repo, the last release tag and the package
  - lists the findings offline with file and line, even without a key
  - drafts and verifies fixes with AI
  - shows each fix for a `y`/`n`/`a`/`q` review and applies only what you approve
  - skips files that have local changes
  - offers `--dry-run`
- Short, plain error messages instead of tracebacks (`--debug` for the full trace).
- Installs with `pipx install git+https://github.com/MoriMomo/ReleaseMinion`.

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
