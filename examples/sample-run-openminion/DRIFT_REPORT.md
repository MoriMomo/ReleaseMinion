# Drift report: `v0.1.24` → `dev`

Run `20261127T102627Z-4d97` · head commit `0c99b45439b3`

| ID | Surface | Change | Symbol | Doc status | Severity | Verifier | Edits |
|---|---|---|---|---|---|---|---|
| F01 | public_export | removed | `focus_project_help` | - | - | REJECTED: The function was not removed at all: `focus_project_help` still exists verbatim at head in `src/openminion/cli/commands/project_launch.py`, so this is a module relocation of an internal CLI help-string helper that no doc file references, not user-facing drift. | 0 |
| F02 | public_export | removed | `resolve_project_repository` | - | - | REJECTED: `resolve_project_repository` is also intact at head in `project_launch.py` with identical logic, making this another cross-module move of a private path-normalization helper that appears in no documentation. | 0 |
| F03 | public_export | added | `MemoryContextSpan` | undocumented_surface | low | DOWNGRADED: `MemoryContextSpan` is genuinely new (a Pydantic offset-validation model in `memory/surfacing/evidence.py`), but it is a low-level internal data structure with no doc references and no user-facing contract, so it does not require documentation. | 0 |
| F04 | public_export | added | `PLUGIN_MANIFEST_CONTRACT_VERSION` | undocumented_surface | low | DOWNGRADED: A new plugin manifest contract version constant is real but is an internal compatibility pin consumed by the loader rather than documented behavior, and the cited candidate doc contains no claims about it. | 0 |
| F05 | public_export | added | `parse_memory_context_spans` | undocumented_surface | low | DOWNGRADED: parse_memory_context_spans lives in the internal memory surfacing evidence helper module and is a plumbing utility, not a documented or exported user-facing API, so its absence from docs is internal drift at most. | 0 |
| F06 | public_export | added | `resolve_repository_root` | undocumented_surface | low | DOWNGRADED: resolve_repository_root is internal plumbing in runtime/project_instructions.py, and the user-facing surface it backs (--repository-root) is already documented, so only the private helper is undocumented. | 0 |
| F07 | cli_flag | added | `--destination` | - | - | REJECTED: The --destination flag is already documented in docs/guides/skill-bundle-export.md, so the 'added CLI flag, no docs' claim is false. | 0 |
| F08 | cli_flag | added | `--repository-root` | - | - | REJECTED: The --repository-root flag is already documented in docs/skill-maintenance.md with usage examples, so there is no documentation gap. | 0 |
| F09 | cli_flag | added | `--security-finding-id` | - | - | REJECTED: `--security-finding-id` is already documented in the `openminion autonomy start` example at docs/security-scanning.md:133, so there is no user-facing drift. | 0 |
| F10 | cli_flag | added | `--security-review-ref` | - | - | REJECTED: `--security-review-ref` likewise already appears in the documented autonomy-start example at docs/security-scanning.md:133, so the flag is covered and the finding is a false positive. | 0 |

## Dropped

- `F01`: verifier: The function was not removed at all: `focus_project_help` still exists verbatim at head in `src/openminion/cli/commands/project_launch.py`, so this is a module relocation of an internal CLI help-string helper that no doc file references, not user-facing drift.
- `F02`: verifier: `resolve_project_repository` is also intact at head in `project_launch.py` with identical logic, making this another cross-module move of a private path-normalization helper that appears in no documentation.
- `F07`: verifier: The --destination flag is already documented in docs/guides/skill-bundle-export.md, so the 'added CLI flag, no docs' claim is false.
- `F08`: verifier: The --repository-root flag is already documented in docs/skill-maintenance.md with usage examples, so there is no documentation gap.
- `F09`: verifier: `--security-finding-id` is already documented in the `openminion autonomy start` example at docs/security-scanning.md:133, so there is no user-facing drift.
- `F10`: verifier: `--security-review-ref` likewise already appears in the documented autonomy-start example at docs/security-scanning.md:133, so the flag is covered and the finding is a false positive.

_Showing 10 of 17 findings (capped)._
