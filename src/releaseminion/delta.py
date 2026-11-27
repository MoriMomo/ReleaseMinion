"""Diff two :class:`~releaseminion.collectors.RefFacts` snapshots into drift findings.

A finding is an added or removed item on one surface (public export, CLI
subcommand, CLI flag, doc symbol reference). Findings are ordered by severity so
the bounded ``max_findings`` cap keeps the highest-impact drift when truncating.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .collectors import RefFacts

# Higher weight = reported first and kept when the max_findings cap truncates.
_SURFACE_SEVERITY = {
    "public_export": 3,  # breaking API surface change
    "cli_subcommand": 2,  # user-facing command change
    "cli_flag": 2,
    "doc_symbol_ref": 1,  # doc drift only
}


class Finding(BaseModel):
    """One added or removed item on one surface."""

    surface: str
    change: str  # "added" | "removed"
    symbol: str
    severity: int


class DriftReport(BaseModel):
    """Bounded, ordered drift between a base ref and a head ref."""

    base_ref: str
    head_ref: str
    findings: list[Finding] = Field(default_factory=list)
    truncated: bool = False
    total_before_cap: int = 0


def _diff_surface(
    surface: str, base: list[str], head: list[str]
) -> list[Finding]:
    base_set, head_set = set(base), set(head)
    severity = _SURFACE_SEVERITY[surface]
    findings = [
        Finding(surface=surface, change="removed", symbol=s, severity=severity)
        for s in sorted(base_set - head_set)
    ]
    findings += [
        Finding(surface=surface, change="added", symbol=s, severity=severity)
        for s in sorted(head_set - base_set)
    ]
    return findings


def compute_drift(
    base: RefFacts, head: RefFacts, *, max_findings: int = 10
) -> DriftReport:
    """Compute the ordered, capped drift report between two snapshots."""
    findings: list[Finding] = []
    findings += _diff_surface("public_export", base.public_exports, head.public_exports)
    findings += _diff_surface(
        "cli_subcommand", base.cli_subcommands, head.cli_subcommands
    )
    findings += _diff_surface("cli_flag", base.cli_flags, head.cli_flags)
    findings += _diff_surface(
        "doc_symbol_ref", base.doc_symbol_refs, head.doc_symbol_refs
    )

    # Removals before additions within a severity tier: a removed public export
    # is the most likely break, so it leads.
    findings.sort(
        key=lambda f: (-f.severity, f.change != "removed", f.surface, f.symbol)
    )

    total = len(findings)
    truncated = total > max_findings
    return DriftReport(
        base_ref=base.ref,
        head_ref=head.ref,
        findings=findings[:max_findings],
        truncated=truncated,
        total_before_cap=total,
    )
