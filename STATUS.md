# Status

**Active** — v0.2.0, built on `openminion==0.1.24`. Use `releaseminion setup` and then `releaseminion check`.

## Works
- Offline `collect` / `drift`, and the code-vs-docs cross-check (about 0.2 s on the OpenMinion repo).
- `analyze` live on DeepSeek through the OpenMinion `releaseminion` profile.
- `apply` with per-edit approval and read-back.

## Known issues and limits
- **Analyst runs tool-free.** OpenMinion 0.1.24 rejects an entry response with parallel tool calls and returns a canned clarify (FINDINGS F-008), so the analyst gets prefetched evidence instead of tools.
- **Verifier may lose its tools.** It runs with tools but falls back to tool-free once if the SDK rejects the run (`telemetry.verifier_mode`).
- **`--max-model-requests` caps agent runs, not model calls.** The SDK makes extra helper calls per run (F-010).
- **Cross-check is literal.** Backticked names and `--flag` tokens are matched; paraphrased mentions are not.
- **Portal not tested.** Cortensor Portal mode is untested because access is pending.

## Roadmap
- GitHub bot: run `check` on pull requests and post fixes as suggested changes.
- Portal (`cortensor-portal`) live run, once access is granted.
- Fix PRs upstream for acknowledged findings.
