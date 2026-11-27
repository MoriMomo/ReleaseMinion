# cli: `openminion agent status` crashes with "no such table: daemon_registry" on a fresh workspace

> Draft — owner: live duplicate check, then file. Upstream issue: _#TBD_

**Version:** openminion 0.1.24, `dev @ 0c99b4543` · Windows 11 · Python 3.11.9 · provider `echo`

## Reproduce (fresh, empty home)
```powershell
$env:OPENMINION_HOME = "$PWD\home"; $env:OPENMINION_DATA_ROOT = "$PWD\home\.openminion"
openminion config init --provider echo --force
openminion agent status --agent-id does-not-exist
```

## Expected
A clean "unknown / not running" status (or a clear "no runtime yet, run X
first"), with no internal error.

## Actual
```
openminion: internal error: OperationalError: no such table: daemon_registry (rerun with --verbosity verbose for a traceback)
```
Exit code is `1`. It works after a `doctor` or a first turn has created the
runtime storage.

## Root cause (observed)
`src/openminion/modules/storage/runtime/registry_store.py:100` runs
`SELECT * FROM daemon_registry ...` before the runtime storage migration that
creates the table (`modules/storage/runtime/migrations.py:155`) has been
applied on this path.

## Impact
This is the first command many users run after `config init`, and it reports an
internal SQLite error.

## Question
Is a fix in scope for Hackathon #5? A proposed fix: run or ensure runtime
migrations before registry reads on the `agent status` path, or treat a missing
table as "no agents registered".
