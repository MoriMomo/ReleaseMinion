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
