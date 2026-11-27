import subprocess

import pytest

from releaseminion.applier import (
    ApplyError,
    check_preconditions,
    make_apply_tool,
    make_approval_callback,
)
from releaseminion.schemas import DocEdit


def _head(repo):
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()


def _edit(old="Call `old_fn` to start", new="Call `new_fn` to start", edit_id="E01"):
    return DocEdit(edit_id=edit_id, finding_id="F01", target_file="docs/guide.md",
                   old_text=old, new_text=new, rationale="old_fn was removed")


def _guide(repo):
    return (repo / "docs/guide.md").read_bytes().decode("utf-8")


def test_apply_tool_writes_and_reads_back(tiny_repo):
    ledger = {}
    tool = make_apply_tool(str(tiny_repo), {"E01": _edit()}, ledger)
    assert tool("E01") == "applied"
    assert ledger == {"E01": "applied"}
    assert "Call `new_fn` to start" in _guide(tiny_repo)


def test_apply_tool_stale_second_run(tiny_repo):
    make_apply_tool(str(tiny_repo), {"E01": _edit()}, {})("E01")
    before = _guide(tiny_repo)
    ledger = {}  # a second apply run starts with a fresh ledger
    tool = make_apply_tool(str(tiny_repo), {"E01": _edit()}, ledger)
    assert tool("E01") == "stale: old_text not found"
    assert ledger["E01"] == "stale: old_text not found"
    assert _guide(tiny_repo) == before


def test_denied_writes_nothing(tiny_repo):
    ledger, shown = {}, []
    before = _guide(tiny_repo)
    callback = make_approval_callback({"E01": _edit()}, str(tiny_repo), ledger,
                                      confirm=lambda diff: shown.append(diff) or False)
    assert callback("apply_doc_edit", {"edit_id": "E01"}, "dangerous") is False
    assert ledger == {"E01": "denied"}
    assert "-Call `old_fn` to start" in shown[0] and "+Call `new_fn` to start" in shown[0]
    assert _guide(tiny_repo) == before


def test_approval_callback_unknown_edit_denied(tiny_repo):
    ledger = {}
    callback = make_approval_callback({}, str(tiny_repo), ledger, confirm=lambda d: True)
    assert callback("apply_doc_edit", {"edit_id": "E99"}, "") is False


def test_precondition_dirty_tree(tiny_repo):
    (tiny_repo / "docs/guide.md").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(ApplyError, match="uncommitted"):
        check_preconditions(str(tiny_repo), _head(tiny_repo), ["docs/guide.md"])


def test_precondition_wrong_head(tiny_repo):
    with pytest.raises(ApplyError, match="HEAD"):
        check_preconditions(str(tiny_repo), "0" * 40, ["docs/guide.md"])


def test_crlf_preserved_on_disk(tiny_repo):
    path = tiny_repo / "docs/guide.md"
    path.write_bytes(_guide(tiny_repo).replace("\n", "\r\n").encode("utf-8"))
    tool = make_apply_tool(str(tiny_repo), {"E01": _edit()}, {})
    assert tool("E01") == "applied"
    raw = path.read_bytes()
    assert b"Call `new_fn` to start" in raw
    assert raw.count(b"\n") == raw.count(b"\r\n")


def test_unknown_edit_id(tiny_repo):
    ledger = {}
    assert make_apply_tool(str(tiny_repo), {}, ledger)("E42") == "unknown edit"
    assert ledger == {"E42": "unknown edit"}


def test_apply_tool_is_dangerous(tiny_repo):
    tool = make_apply_tool(str(tiny_repo), {}, {})
    assert tool.tool_decl.name == "apply_doc_edit"


def test_run_apply_falls_back_when_agent_skips_tool(tiny_repo, tmp_path, monkeypatch):
    import openminion

    from releaseminion.applier import run_apply
    from releaseminion.artifacts import RunBundle, write_run
    from releaseminion.delta import DriftReport
    from releaseminion.merge import MergedResult

    class _IdleAgent:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def run(self, prompt, approval_callback=None, **kwargs):
            return None  # e.g. SDK canned clarify: no tool call happened

    monkeypatch.setattr(openminion, "Agent", _IdleAgent)
    run_dir = tmp_path / "run"
    write_run(run_dir, RunBundle(
        run_id="r1", repo=str(tiny_repo), base_ref="v1", head_ref="v2",
        head_commit=_head(tiny_repo), drift=DriftReport(base_ref="v1", head_ref="v2"),
        merged=MergedResult(accepted_edits=[_edit(), _edit("`keep_fn`.", "`keep_fn` (x).", "E02")]),
    ))
    answers = iter([True, False])
    ledger, mode = run_apply(run_dir, str(tiny_repo), agent_id=None,
                             confirm=lambda diff: next(answers), max_model_requests=8)
    assert mode == "agent+direct_fallback"
    assert ledger == {"E01": "applied", "E02": "denied"}
    assert "Call `new_fn` to start" in _guide(tiny_repo)


def _bundle_dir(tiny_repo, tmp_path, edits):
    from releaseminion.artifacts import RunBundle, write_run
    from releaseminion.delta import DriftReport
    from releaseminion.merge import MergedResult

    run_dir = tmp_path / "run"
    write_run(run_dir, RunBundle(
        run_id="r1", repo=str(tiny_repo), base_ref="v1", head_ref="v2",
        head_commit=_head(tiny_repo), drift=DriftReport(base_ref="v1", head_ref="v2"),
        merged=MergedResult(accepted_edits=edits)))
    return run_dir


def test_turn_timeout_during_human_approval_falls_back(tiny_repo, tmp_path, monkeypatch):
    """Review Critical 1: approval time counts against the turn deadline."""
    import openminion

    from releaseminion.applier import RUN_TIMEOUT_SECONDS, run_apply

    seen = {}

    class _SlowAgent:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def run(self, prompt, approval_callback=None, timeout_seconds=None):
            seen["timeout"] = timeout_seconds
            raise openminion.TurnTimeoutError("Turn execution timed out after 90.00 seconds.")

    monkeypatch.setattr(openminion, "Agent", _SlowAgent)
    run_dir = _bundle_dir(tiny_repo, tmp_path, [_edit()])
    ledger, mode = run_apply(run_dir, str(tiny_repo), agent_id=None,
                             confirm=lambda diff: True, max_model_requests=8)
    assert seen["timeout"] == RUN_TIMEOUT_SECONDS >= 1800
    assert ledger == {"E01": "applied"}
    assert mode == "turn_timeout+direct_fallback"


def test_repeated_tool_call_keeps_applied_and_does_not_prompt(tiny_repo):
    """Review Important 1: a model repeating an edit id must not corrupt the ledger."""
    ledger, prompts = {}, []
    edits = {"E01": _edit()}
    tool = make_apply_tool(str(tiny_repo), edits, ledger)
    callback = make_approval_callback(edits, str(tiny_repo), ledger,
                                      confirm=lambda d: prompts.append(d) or True)
    assert callback("apply_doc_edit", {"edit_id": "E01"}, "a") and tool("E01") == "applied"
    assert callback("apply_doc_edit", {"edit_id": "E01"}, "b") is False
    assert tool("E01") == "already applied"
    assert ledger == {"E01": "applied"} and len(prompts) == 1
