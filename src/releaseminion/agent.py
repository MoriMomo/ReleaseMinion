"""Reasoning layer: turn a deterministic drift report into a readiness verdict.

Stage 1 (:mod:`releaseminion.delta`) produces a factual, bounded drift report with
no model involved. This module feeds that report to an OpenMinion ``Agent`` backed
by the configured provider (DeepSeek by default) and asks for a typed
``ReadinessVerdict`` via ``output_type``, so the model's answer is schema-validated
rather than free text. An optional bounded ``subagent`` verifier second-guesses the
verdict, exercising the delegation building block.

The model never sees raw git diffs: it only receives the structured findings the
deterministic stage already extracted, which keeps the request bounded and the
reasoning grounded in facts the pipeline can defend.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .delta import DriftReport

# Imported lazily inside functions so importing releaseminion (e.g. for the
# collectors/CLI) never requires the openminion runtime to be installed/configured.


class ReadinessVerdict(BaseModel):
    """Schema-validated readiness judgement produced by the model."""

    decision: str = Field(description="One of: go, no-go, caution.")
    summary: str = Field(description="One-sentence rationale.")
    breaking_changes: list[str] = Field(
        default_factory=list,
        description="Findings that look like breaking public-surface removals.",
    )
    doc_drift: list[str] = Field(
        default_factory=list,
        description="Findings that indicate docs are out of sync with the code surface.",
    )


_INSTRUCTIONS = (
    "You are a release-readiness reviewer. You are given a structured drift report "
    "between two git refs of a Python SDK: added/removed public exports, CLI "
    "subcommands, CLI flags, and documentation symbol references. Judge release "
    "readiness from these facts only. A removed public export or removed CLI "
    "surface is a likely breaking change and should push toward 'no-go' or "
    "'caution'. Additions alone are usually 'go'. Doc-only drift is 'caution' at "
    "most. Return JSON matching the requested schema; do not invent findings that "
    "are not in the report."
)


def _render_report(report: DriftReport) -> str:
    """Compact, deterministic text form of the report for the prompt."""
    lines = [
        f"Base ref: {report.base_ref}",
        f"Head ref: {report.head_ref}",
        f"Total findings before cap: {report.total_before_cap}"
        + (" (truncated)" if report.truncated else ""),
        "Findings:",
    ]
    if not report.findings:
        lines.append("  (none on the scanned surfaces)")
    for f in report.findings:
        lines.append(f"  - [{f.surface}] {f.change}: {f.symbol}")
    return "\n".join(lines)


class ModelRequestBudgetError(RuntimeError):
    """The run would need more agent runs than ``max_model_requests`` allows."""


def assess_readiness(
    report: DriftReport,
    *,
    agent_id: str | None = None,
    verify: bool = False,
    max_model_requests: int = 8,
) -> ReadinessVerdict:
    """Run the configured Agent over ``report`` and return a typed verdict.

    Raises :class:`openminion.AgentOutputValidationError` if the model returns text
    that does not satisfy :class:`ReadinessVerdict`, and
    :class:`openminion.ProviderError` on a transport/provider failure. The CLI
    surfaces both rather than hiding them, since both are real model-behavior
    signals worth reporting.

    Raises :class:`ModelRequestBudgetError` before any model call if the planned
    agent runs (1, or 2 with ``verify``) exceed ``max_model_requests``. The SDK's
    ``Agent`` exposes no per-run request cap, so the budget is enforced here.
    """
    planned = 2 if verify else 1
    if planned > max_model_requests:
        raise ModelRequestBudgetError(
            f"run needs {planned} agent run(s) but max_model_requests={max_model_requests}"
        )

    from openminion import Agent

    prompt = (
        "Assess release readiness from this drift report and return the verdict "
        "as JSON.\n\n" + _render_report(report)
    )

    with Agent(
        agent_id=agent_id,
        instructions=_INSTRUCTIONS,
        output_type=ReadinessVerdict,
        session_id="releaseminion-readiness",
    ) as agent:
        verdict = agent.run(prompt).output

    if verify:
        verdict = _verify_verdict(report, verdict, agent_id=agent_id)
    return verdict


def _verify_verdict(
    report: DriftReport,
    verdict: ReadinessVerdict,
    *,
    agent_id: str | None,
) -> ReadinessVerdict:
    """Bounded subagent cross-check: keep the verdict unless the drift clearly
    contradicts it. Exercises the delegation building block.
    """
    from openminion import Agent, subagent

    removed = [f.symbol for f in report.findings if f.change == "removed"]
    check_prompt = (
        "A reviewer produced this release verdict:\n"
        f"  decision={verdict.decision}\n  summary={verdict.summary}\n\n"
        f"The report has {len(removed)} removed public/CLI symbol(s): "
        f"{', '.join(removed) if removed else '(none)'}.\n"
        "In one sentence, state whether the decision is consistent with the "
        "presence or absence of removals. Do not change the decision."
    )
    with Agent(name="coordinator", agent_id=agent_id) as parent:
        reviewer = subagent(
            parent,
            name="verifier",
            instructions="Sanity-check a release decision against the drift facts.",
            timeout_seconds=120,
        )
        note = reviewer.run(check_prompt).text

    # Record the verifier's note without overriding the primary verdict; a human
    # reads it alongside. Appending keeps the typed contract intact.
    verdict.summary = f"{verdict.summary} [verifier: {note.strip()}]"
    return verdict


# --- analyze: analyst Agent + adversarial verifier subagent -------------------

_ANALYST_INSTRUCTIONS = (
    "You are a documentation-drift analyst for a Python SDK release. You receive "
    "JSON items: deterministic findings about code surface that changed between "
    "two git refs, with the doc locations where docs are now wrong. For EVERY item "
    "return an assessment (user_facing, severity high|medium|low, short note). "
    "For a stale_doc_ref item, draft DocEdits that fix the stale mention in the "
    "files listed in its hits. For an undocumented_surface item with a "
    "candidate_doc, you may draft one DocEdit that adds a short mention there. "
    "Rules for edits: edit ONLY files named in that item's hits or candidate_doc; "
    "old_text must be copied exactly from the file at the head ref (read it with "
    "doc_excerpt first) and must occur exactly once, so include enough surrounding "
    "text; use source_symbol to learn what replaced a removed symbol and never "
    "invent APIs. Add one changelog entry per user-facing item. Use edit_id values "
    "E01, E02, ... Return only JSON matching the schema."
)

_VERIFIER_INSTRUCTIONS = (
    "You are an adversarial reviewer of a docs-drift analysis. Judge every finding: "
    "CONFIRMED (real user-facing drift), DOWNGRADED (real but minor, internal, "
    "experimental, or dev-only), or REJECTED (not user-facing drift at all, e.g. "
    "test-only or private surface, or already documented elsewhere - check with "
    "doc_search). Judge every edit: ACCEPT only if its new_text is accurate "
    "(verify against source_symbol) and actually fixes its finding; otherwise "
    "REJECT. Give a one-sentence reason for each. Return only JSON matching the "
    "schema."
)


def _renumber_edits(analysis):
    """Guarantee unique, stable edit ids before the verifier sees them."""
    for index, edit in enumerate(analysis.edits, start=1):
        edit.edit_id = f"E{index:02d}"
    return analysis


def run_analysis(
    items,
    tools: list,
    *,
    agent_id: str | None,
    session_id: str,
    verify: bool,
    max_model_requests: int,
):
    """Analyst (+ optional verifier subagent) over ``items``.

    Returns ``(AnalysisResult, VerifierReport | None, telemetry)``. The budget is
    checked before any model call. Telemetry records one entry per agent run with
    wall time and the SDK's run stats (tool rounds, tokens when reported).
    """
    import json
    import time

    from .schemas import AnalysisResult, VerifierReport

    planned = 2 if verify else 1
    if planned > max_model_requests:
        raise ModelRequestBudgetError(
            f"run needs {planned} agent run(s) but max_model_requests={max_model_requests}"
        )

    from openminion import Agent, subagent

    payload = json.dumps([i.model_dump(mode="json") for i in items], separators=(",", ":"))
    telemetry: dict = {"runs": []}

    def _timed(name, agent, prompt):
        start = time.perf_counter()
        result = agent.run(prompt)
        telemetry["runs"].append(
            {
                "name": name,
                "elapsed_ms": round((time.perf_counter() - start) * 1000, 1),
                "stats": dict(result.stats or {}),
            }
        )
        return result

    verifier_report = None
    with Agent(
        agent_id=agent_id,
        name="analyst",
        instructions=_ANALYST_INSTRUCTIONS,
        output_type=AnalysisResult,
        tools=tools,
        session_id=session_id,
    ) as analyst:
        analysis = _renumber_edits(
            _timed("analyst", analyst, "Analyze these drift items:\n" + payload).output
        )
        if verify:
            reviewer = subagent(
                analyst,
                name="verifier",
                instructions=_VERIFIER_INSTRUCTIONS,
                tools=tools,
                output_type=VerifierReport,
                timeout_seconds=180,
            )
            prompt = (
                "Findings:\n" + payload + "\n\nAnalyst edits:\n"
                + json.dumps([e.model_dump() for e in analysis.edits], separators=(",", ":"))
            )
            verifier_report = _timed("verifier", reviewer, prompt).output
    return analysis, verifier_report, telemetry
