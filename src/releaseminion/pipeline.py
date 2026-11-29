"""Reusable analysis pipeline shared by ``analyze`` and ``check``.

``prepare_run`` is fully deterministic (no model). ``analyze_run`` adds the
analyst + verifier, merge and patch. Model errors propagate to the caller,
which decides how to present them.
"""

from __future__ import annotations

from pathlib import Path

from rich.table import Table

from . import agent
from .artifacts import RunBundle, new_run_id
from .collectors import _git, _read_blobs, collect_ref_facts
from .crosscheck import collect_doc_texts, cross_check
from .delta import compute_drift
from .doc_tools import gather_evidence, make_read_tools
from .merge import MergedResult, merge
from .patcher import build_patch
from .schemas import build_items


def prepare_run(
    repo: str, base: str, head: str, *, package_root: str, docs_root: str, max_findings: int
) -> RunBundle:
    """Collect both refs, diff, cross-check docs, prefetch evidence. Raises _GitError."""
    base_facts = collect_ref_facts(repo, base, package_root=package_root, docs_root=docs_root)
    head_facts = collect_ref_facts(repo, head, package_root=package_root, docs_root=docs_root)
    head_commit = _git(repo, "rev-parse", f"{head}^{{commit}}").strip()
    report = compute_drift(base_facts, head_facts, max_findings=max_findings)
    head_docs = collect_doc_texts(repo, head, docs_root)
    items = build_items(report, cross_check(report, head_facts, head_docs))
    for item in items:
        item.evidence = gather_evidence(repo, base, head, item, package_root, head_docs)
    return RunBundle(
        run_id=new_run_id(), repo=str(Path(repo).resolve()), base_ref=base, head_ref=head,
        head_commit=head_commit, drift=report, items=items, merged=MergedResult(items=items),
    )


def analyze_run(
    bundle: RunBundle,
    *,
    package_root: str,
    docs_root: str,
    agent_id: str,
    verify: bool,
    max_model_requests: int,
) -> RunBundle:
    """Analyst (+ verifier), merge, validate and diff. No items -> unchanged, no model."""
    if not bundle.items:
        return bundle
    repo, base, head = bundle.repo, bundle.base_ref, bundle.head_ref
    tools = make_read_tools(repo, base, head, package_root, docs_root)
    analysis, verifier, telemetry = agent.run_analysis(
        bundle.items, tools, agent_id=agent_id, session_id=f"releaseminion-{bundle.run_id}",
        verify=verify, max_model_requests=max_model_requests,
    )
    merged = merge(bundle.items, analysis, verifier)
    targets = sorted({e.target_file for e in merged.accepted_edits})
    patch, rejected = build_patch(merged.accepted_edits, _read_blobs(repo, head, targets))
    merged.dropped.update(rejected)
    merged.accepted_edits = [e for e in merged.accepted_edits if e.edit_id not in rejected]
    bundle.analysis, bundle.verifier, bundle.merged = analysis, verifier, merged
    bundle.patch, bundle.telemetry = patch, telemetry
    return bundle


def findings_table(bundle: RunBundle, title: str) -> Table:
    """The analysis table shared by ``analyze`` and ``check``."""
    verifier = bundle.verifier
    verdicts = {v.finding_id: v.verdict for v in (verifier.findings if verifier else [])}
    severity = {a.finding_id: a.severity for a in bundle.merged.assessments}
    edit_count: dict[str, int] = {}
    for e in bundle.merged.accepted_edits:
        edit_count[e.finding_id] = edit_count.get(e.finding_id, 0) + 1
    table = Table(title=title)
    for column in ("ID", "Surface", "Change", "Symbol", "Doc status", "Severity", "Verifier", "Edits"):
        table.add_column(column)
    for item in bundle.items:
        table.add_row(
            item.finding_id, item.surface, item.change, item.symbol, item.kind or "-",
            severity.get(item.finding_id, "-"), verdicts.get(item.finding_id, "unverified"),
            str(edit_count.get(item.finding_id, 0)),
        )
    return table
