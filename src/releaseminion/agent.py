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
    "old_text must be copied exactly from a hit or anchor line shown in the item "
    "(without the line-number prefix) and must occur exactly once, so prefer a "
    "whole line; ground every edit in the item's evidence (source, mentions, "
    "anchor lines) and never invent APIs. Add one changelog entry per "
    "user-facing item. Use edit_id values E01, E02, ... Return ONLY a JSON object "
    'of exactly this shape: {"assessments":[{"finding_id","user_facing","severity",'
    '"note"}],"edits":[{"edit_id","finding_id","target_file","old_text","new_text",'
    '"rationale"}],"changelog":[{"finding_id","text"}]} with one assessment per item.'
)

_VERIFIER_INSTRUCTIONS = (
    "You are an adversarial reviewer of a docs-drift analysis. Judge every finding: "
    "CONFIRMED (real user-facing drift), DOWNGRADED (real but minor, internal, "
    "experimental, or dev-only), or REJECTED (not user-facing drift at all, e.g. "
    "test-only or private surface, or already documented elsewhere - check with "
    "doc_search). Judge every edit: ACCEPT only if its new_text is accurate "
    "(verify against source_symbol) and actually fixes its finding; otherwise "
    "REJECT. Give a one-sentence reason for each. Return ONLY a JSON object of "
    'exactly this shape: {"findings":[{"finding_id","verdict","reason"}],'
    '"edits":[{"edit_id","verdict","reason"}]} covering every finding and edit.'
)


_JSON_ONLY = (
    "\n\nReply with ONLY the JSON object described in your instructions: "
    "no prose, no Markdown table, no code fence."
)


BATCH_SIZE = 4
# OpenMinion's default turn timeout is 90 s; a reasoning model on a 4-item batch
# can exceed it, so each agent run gets an explicit, bounded timeout.
RUN_TIMEOUT_SECONDS = 300


def run_analysis(
    items,
    tools: list,
    *,
    agent_id: str | None,
    session_id: str,
    verify: bool,
    max_model_requests: int,
    batch_size: int = BATCH_SIZE,
):
    """Analyst (+ optional verifier subagent) over ``items``, in small batches.

    * Batches: OpenMinion 0.1.24 caps every decision call at 2000 output tokens
      (``brain/loop/orchestration.py``), so a 10-item JSON answer plus model
      reasoning is truncated (``finish_reason=length``, F-014). Each batch's
      answer fits.
    * The analyst runs WITHOUT tools on prefetched evidence (parallel tool calls
      at entry are rejected, F-008). A prose reply gets one self-contained
      "restate as JSON" repair (F-012/F-013).
    * The verifier gets READ_ONLY tools and a lean prompt; if the SDK rejects
      the tool run it is re-run once tool-free (``telemetry["verifier_mode"]``).

    Budget (agent runs, worst case) per batch: analyst + repair = 2, ``verify``
    adds verifier + fallback = 4. Checked before any model call.
    """
    import json
    import time

    from .salvage import salvage_analysis, salvage_verifier
    from .schemas import AnalysisResult, VerifierReport

    batches = [items[i : i + batch_size] for i in range(0, len(items), batch_size)]
    planned = len(batches) * (4 if verify else 2)
    if planned > max_model_requests:
        raise ModelRequestBudgetError(
            f"run may need {planned} agent run(s) for {len(batches)} batch(es) "
            f"but max_model_requests={max_model_requests}"
        )

    import openminion

    telemetry: dict = {"runs": [], "verifier_mode": None, "batches": len(batches)}
    current_batch = ["1/1"]

    def _timed(name, agent, prompt):
        start = time.perf_counter()
        entry: dict = {"name": name, "batch": current_batch[0]}
        try:
            result = agent.run(prompt, timeout_seconds=RUN_TIMEOUT_SECONDS)
            entry["stats"] = dict(result.stats or {})
            entry["text"] = str(getattr(result, "text", "") or "")[:2000]
            return result
        except Exception as exc:
            entry["error"] = type(exc).__name__
            raise
        finally:
            entry["elapsed_ms"] = round((time.perf_counter() - start) * 1000, 1)
            telemetry["runs"].append(entry)

    def _typed(name, agent, prompt, salvage):
        """Run; if the reply misses the schema, try deterministic salvage first."""
        try:
            return _timed(name, agent, prompt).output
        except openminion.AgentOutputValidationError as exc:
            fixed = salvage(exc.raw_text)
            if fixed is None:
                raise
            telemetry["runs"][-1]["salvaged"] = True
            telemetry["runs"][-1]["raw"] = (exc.raw_text or "")[:8000]
            return fixed

    def _dump(batch, *, lean: bool) -> str:
        exclude = {"evidence"} if lean else None
        return json.dumps(
            [i.model_dump(mode="json", exclude=exclude) for i in batch], separators=(",", ":")
        )

    combined = AnalysisResult(assessments=[], edits=[], changelog=[])
    verdicts = VerifierReport(findings=[], edits=[]) if verify else None
    def _analyst(session: str):
        # A fresh session per run: a 2nd user turn in an active OpenMinion session
        # needs a task_update the model omits -> canned clarify (F-008).
        return openminion.Agent(
            agent_id=agent_id,
            name="analyst",
            instructions=_ANALYST_INSTRUCTIONS,
            output_type=AnalysisResult,
            session_id=session,
        )

    for index, batch in enumerate(batches, start=1):
        current_batch[0] = f"{index}/{len(batches)}"
        payload = _dump(batch, lean=False)
        with _analyst(f"{session_id}-b{index}") as analyst:
            try:
                result = _typed(
                    "analyst", analyst, "Analyze these drift items:\n" + payload + _JSON_ONLY,
                    salvage_analysis,
                )
            except openminion.AgentOutputValidationError as exc:
                prose = (exc.raw_text or "")[:12000]
                telemetry.setdefault("analyst_prose_replies", []).append(prose[:500])
                with _analyst(f"{session_id}-b{index}-repair") as repairer:
                    result = _typed(
                        "analyst_json_repair",
                        repairer,
                        "Drift items:\n" + payload
                        + "\n\nYour analysis of these items (not in the required format):\n"
                        + prose
                        + "\n\nRestate exactly that analysis as the required JSON object."
                        + _JSON_ONLY,
                        salvage_analysis,
                    )
            offset = len(combined.edits)
            for n, edit in enumerate(result.edits, start=offset + 1):
                edit.edit_id = f"E{n:02d}"
            combined.assessments += result.assessments
            combined.edits += result.edits
            combined.changelog += result.changelog

            if not verify:
                continue
            edits_json = json.dumps(
                [e.model_dump() for e in result.edits], separators=(",", ":")
            )

            def _prompt(findings: str, edits_json: str = edits_json) -> str:
                return (
                    "Findings:\n" + findings + "\n\nAnalyst edits:\n" + edits_json + _JSON_ONLY
                )

            def _verifier(with_tools: bool, parent=analyst):
                return openminion.subagent(
                    parent,
                    name="verifier",
                    instructions=_VERIFIER_INSTRUCTIONS
                    + ("" if with_tools else " Use only the evidence in each finding."),
                    tools=tools if with_tools else None,
                    output_type=VerifierReport,
                    timeout_seconds=180,
                )

            try:
                report = _typed(
                    "verifier", _verifier(True), _prompt(_dump(batch, lean=True)),
                    salvage_verifier,
                )
                mode = "tools"
            except openminion.AgentOutputValidationError as exc:
                telemetry.setdefault("verifier_tools_errors", []).append(
                    (exc.raw_text or "")[:300]
                )
                report = _typed(
                    "verifier_fallback", _verifier(False), _prompt(payload), salvage_verifier
                )
                mode = "no_tools_fallback"
            previous = telemetry["verifier_mode"]
            telemetry["verifier_mode"] = mode if previous in (None, mode) else "mixed"
            verdicts.findings += report.findings
            verdicts.edits += report.edits
    return combined, verdicts, telemetry
