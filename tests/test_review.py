import subprocess

import pytest
from rich.console import Console

from releaseminion.review import InlineReview
from releaseminion.schemas import DocEdit


def _review(answers):
    calls = []
    it = iter(answers)

    def _prompt(text):
        calls.append(text)
        return next(it)

    import io

    return InlineReview(console=Console(file=io.StringIO()), prompt_fn=_prompt), calls


def test_inline_review_answers():
    review, calls = _review(["y", "n", "a"])
    assert [review(f"diff {i}") for i in range(5)] == [True, False, True, True, True]
    assert len(calls) == 3


def test_inline_review_quit():
    review, calls = _review(["q"])
    assert [review(f"diff {i}") for i in range(3)] == [False, False, False]
    assert len(calls) == 1 and review.state.quit


def test_inline_review_reprompts_on_garbage():
    review, calls = _review(["x", "y"])
    assert review("diff") is True and len(calls) == 2


def _head(repo):
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()


def _idle(monkeypatch):
    import openminion

    class _IdleAgent:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def run(self, *args, **kwargs):
            return None

    monkeypatch.setattr(openminion, "Agent", _IdleAgent)


def _run_dir(tiny_repo, tmp_path, head_commit):
    from releaseminion.artifacts import RunBundle, write_run
    from releaseminion.delta import DriftReport
    from releaseminion.merge import MergedResult

    edits = [
        DocEdit(edit_id="E01", finding_id="F01", target_file="docs/guide.md",
                old_text="Call `old_fn` to start", new_text="Call `new_fn` to start", rationale="r"),
        DocEdit(edit_id="E02", finding_id="F01", target_file="README.md",
                old_text="See `keep_fn`.", new_text="See `keep_fn` (stable).", rationale="r"),
    ]
    run_dir = tmp_path / "run"
    write_run(run_dir, RunBundle(run_id="r1", repo=str(tiny_repo), base_ref="v1", head_ref="v2",
                                 head_commit=head_commit, drift=DriftReport(base_ref="v1", head_ref="v2"),
                                 merged=MergedResult(accepted_edits=edits)))
    return run_dir


def test_nonstrict_skips_dirty_file_keeps_others(tiny_repo, tmp_path, monkeypatch):
    from releaseminion.applier import run_apply

    _idle(monkeypatch)
    (tiny_repo / "README.md").write_text("# pkg\n\nSee `keep_fn`. Local note.\n", encoding="utf-8")
    ledger, _mode = run_apply(_run_dir(tiny_repo, tmp_path, _head(tiny_repo)), str(tiny_repo),
                              agent_id=None, confirm=lambda d: True, max_model_requests=8,
                              strict=False)
    assert ledger == {"E01": "applied", "E02": "skipped: file has local changes"}
    assert "Local note." in (tiny_repo / "README.md").read_text(encoding="utf-8")


def test_nonstrict_still_requires_head_match(tiny_repo, tmp_path, monkeypatch):
    from releaseminion.applier import ApplyError, run_apply

    _idle(monkeypatch)
    with pytest.raises(ApplyError, match="HEAD"):
        run_apply(_run_dir(tiny_repo, tmp_path, "0" * 40), str(tiny_repo), agent_id=None,
                  confirm=lambda d: True, max_model_requests=8, strict=False)
