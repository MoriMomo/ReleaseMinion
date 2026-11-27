# cli: an explicit missing --config silently succeeds (rc=0) in skillctl, retrievectl and a2actl

> Draft — owner: live duplicate check, then file. Upstream issue: _#TBD_
> Not the same as #573 (that one is first-run with no config given at all).

**Version:** openminion 0.1.24, `dev @ 0c99b4543` · Windows 11 · Python 3.11.9

## Reproduce
```
skillctl    --config C:\does\not\exist.json list
retrievectl --config C:\does\not\exist.json status
a2actl      --config C:\does\not\exist.json agents list
```
These are also run by `releaseminion\scripts\bug_probes\probe_clis.py`.

## Expected
When a user **explicitly** passes a `--config` path that doesn't exist, the
command exits non-zero with a clear "config file not found" error. `memctl` and
`opsctl` already do this.

## Actual
All three exit `0` and print output built from the built-in defaults, as if no
`--config` had been given.

## Root cause
- `src/openminion/modules/retrieve/config.py:182-188`: when the resolved path
  doesn't exist, `payload = {}` and `path_source = "default_integrated"`.
- `src/openminion/modules/skill/config.py:123-135`: `not cfg_path.exists()`
  returns a default `SkillConfig`. Also, `skill/cli.py` sets
  `default=DEFAULT_CONFIG_FILENAME`, so "omitted" and "explicit" look the same.

## Impact
A typo in a config path makes the CLI run against the default home and data. An
operator can believe they're inspecting one environment while reading another.

## Question
Is a fix in scope for Hackathon #5? A proposed fix: keep the default-integrated
fallback only when `--config` is omitted, and raise when an explicit path is
missing. Add CLI regression tests for all three.
