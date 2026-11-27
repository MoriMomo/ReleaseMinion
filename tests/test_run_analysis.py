"""run_analysis wiring with fake OpenMinion agents (no model, no runtime)."""

from typing import ClassVar

import openminion
import pytest

from releaseminion import agent as agent_module
from releaseminion.schemas import AnalysisItem, AnalysisResult, DocEdit, VerifierReport


class _Result:
    def __init__(self, output):
        self.output, self.stats = output, {"llm_calls": 1}


class _FakeAgent:
    created: ClassVar[list] = []
    run_kwargs: ClassVar[list] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        _FakeAgent.created.append(kwargs)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, prompt, **kwargs):
        _FakeAgent.run_kwargs.append(kwargs)
        edit = DocEdit(edit_id="X", finding_id="F01", target_file="docs/a.md",
                       old_text="a", new_text="b", rationale="r")
        return _Result(AnalysisResult(assessments=[], edits=[edit, edit.model_copy()], changelog=[]))


class _Verifier:
    def __init__(self, fail):
        self.fail = fail

    def run(self, prompt, **kwargs):
        if self.fail:
            raise openminion.AgentOutputValidationError("canned clarify", raw_text="I could not")
        return _Result(VerifierReport(findings=[], edits=[]))


@pytest.fixture
def fakes(monkeypatch):
    _FakeAgent.created = []
    calls = []

    def _subagent(parent, **kwargs):
        calls.append(kwargs)
        return _Verifier(fail=bool(kwargs.get("tools")))

    monkeypatch.setattr(openminion, "Agent", _FakeAgent)
    monkeypatch.setattr(openminion, "subagent", _subagent)
    return calls


ITEMS = [AnalysisItem(finding_id="F01", surface="public_export", change="removed", symbol="x")]


def test_analyst_runs_without_tools_and_ids_renumbered(fakes):
    analysis, _, _ = agent_module.run_analysis(
        ITEMS, ["tool"], agent_id="a", session_id="s", verify=False, max_model_requests=8)
    assert "tools" not in _FakeAgent.created[0] or not _FakeAgent.created[0]["tools"]
    assert [e.edit_id for e in analysis.edits] == ["E01", "E02"]


def test_verifier_falls_back_without_tools(fakes):
    _, verifier, telemetry = agent_module.run_analysis(
        ITEMS, ["tool"], agent_id="a", session_id="s", verify=True, max_model_requests=8)
    assert verifier == VerifierReport(findings=[], edits=[])
    assert [bool(c.get("tools")) for c in fakes] == [True, False]
    assert telemetry["verifier_mode"] == "no_tools_fallback"
    assert [r["name"] for r in telemetry["runs"]] == ["analyst", "verifier", "verifier_fallback"]


def test_verify_budget_counts_fallback(fakes):
    with pytest.raises(agent_module.ModelRequestBudgetError):
        agent_module.run_analysis(
            ITEMS, ["tool"], agent_id="a", session_id="s", verify=True, max_model_requests=2)


def test_verifier_tools_prompt_omits_evidence(fakes, monkeypatch):
    prompts = []
    orig = _Verifier.run

    def _spy(self, prompt, **kwargs):
        prompts.append(prompt)
        return orig(self, prompt, **kwargs)

    monkeypatch.setattr(_Verifier, "run", _spy)
    item = ITEMS[0].model_copy(update={"evidence": ["source@base def x(): EVIDENCE"]})
    _, _, telemetry = agent_module.run_analysis(
        [item], ["tool"], agent_id="a", session_id="s", verify=True, max_model_requests=8)
    assert "EVIDENCE" not in prompts[0]
    assert "EVIDENCE" in prompts[1]
    assert "text" in telemetry["runs"][0]


def test_analyst_prose_reply_gets_one_json_repair(fakes, monkeypatch):
    prompts = []
    orig = _FakeAgent.run

    def _prose_then_json(self, prompt, **kwargs):
        prompts.append(prompt)
        if len(prompts) == 1:
            raise openminion.AgentOutputValidationError("prose", raw_text="| ID | table |")
        return orig(self, prompt, **kwargs)

    monkeypatch.setattr(_FakeAgent, "run", _prose_then_json)
    analysis, _, telemetry = agent_module.run_analysis(
        ITEMS, [], agent_id="a", session_id="s", verify=False, max_model_requests=8)
    assert len(analysis.edits) == 2
    assert [r["name"] for r in telemetry["runs"]] == ["analyst", "analyst_json_repair"]
    assert "ONLY the JSON object" in prompts[0] and "ONLY the JSON object" in prompts[1]
    # Self-contained: session history does not carry the first payload (live F-013).
    assert '"finding_id":"F01"' in prompts[1]
    assert "| ID | table |" in prompts[1]


def test_budget_counts_repair_runs(fakes):
    with pytest.raises(agent_module.ModelRequestBudgetError):
        agent_module.run_analysis(
            ITEMS, [], agent_id="a", session_id="s", verify=False, max_model_requests=1)
    with pytest.raises(agent_module.ModelRequestBudgetError):
        agent_module.run_analysis(
            ITEMS, [], agent_id="a", session_id="s", verify=True, max_model_requests=3)


def _items(n):
    return [AnalysisItem(finding_id=f"F{i:02d}", surface="public_export", change="removed",
                         symbol=f"s{i}") for i in range(1, n + 1)]


def test_items_are_analyzed_in_batches_of_four(fakes, monkeypatch):
    prompts = []
    orig = _FakeAgent.run

    def _spy(self, prompt, **kwargs):
        prompts.append(prompt)
        return orig(self, prompt, **kwargs)

    monkeypatch.setattr(_FakeAgent, "run", _spy)
    analysis, _, telemetry = agent_module.run_analysis(
        _items(9), [], agent_id="a", session_id="s", verify=False, max_model_requests=8)
    assert len(prompts) == 3
    assert '"F05"' in prompts[1] and '"F04"' not in prompts[1]
    assert [r["batch"] for r in telemetry["runs"]] == ["1/3", "2/3", "3/3"]
    assert [e.edit_id for e in analysis.edits] == [f"E{i:02d}" for i in range(1, 7)]


def test_budget_scales_with_batches(fakes):
    with pytest.raises(agent_module.ModelRequestBudgetError, match="12"):
        agent_module.run_analysis(
            _items(9), [], agent_id="a", session_id="s", verify=True, max_model_requests=11)


def test_natural_json_shape_is_salvaged_without_repair_run(fakes, monkeypatch):
    raw = ('releaseminion: {"items":[{"finding_id":"F01","user_facing":true,'
           '"severity":"high","note":"n","edits":[]}]}')

    def _natural(self, prompt, **kwargs):
        raise openminion.AgentOutputValidationError("shape", raw_text=raw)

    monkeypatch.setattr(_FakeAgent, "run", _natural)
    analysis, _, telemetry = agent_module.run_analysis(
        ITEMS, [], agent_id="a", session_id="s", verify=False, max_model_requests=8)
    assert analysis.assessments[0].severity == "high"
    assert [r["name"] for r in telemetry["runs"]] == ["analyst"]
    assert telemetry["runs"][0]["salvaged"] is True
    assert telemetry["runs"][0]["raw"] == raw


def test_runs_pass_explicit_timeout(fakes):
    _FakeAgent.run_kwargs = []
    agent_module.run_analysis(ITEMS, [], agent_id="a", session_id="s", verify=False,
                              max_model_requests=8)
    assert _FakeAgent.run_kwargs[0]["timeout_seconds"] == agent_module.RUN_TIMEOUT_SECONDS


def test_each_batch_and_repair_gets_a_fresh_session(fakes, monkeypatch):
    """Live F-008: a 2nd user turn in an active session needs a task_update the
    model omits -> canned clarify. Every run must start a new session."""
    calls = {"n": 0}
    orig = _FakeAgent.run

    def _first_fails(self, prompt, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise openminion.AgentOutputValidationError("prose", raw_text="| table |")
        return orig(self, prompt, **kwargs)

    monkeypatch.setattr(_FakeAgent, "run", _first_fails)
    agent_module.run_analysis(_items(5), [], agent_id="a", session_id="s", verify=False,
                              max_model_requests=8)
    sessions = [c["session_id"] for c in _FakeAgent.created]
    assert len(sessions) == 3 and len(set(sessions)) == 3
    assert all(s.startswith("s-") for s in sessions)
