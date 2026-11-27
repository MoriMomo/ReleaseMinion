# ruff: noqa: B008
# Typer's API requires `typer.Option(...)` / `typer.Argument(...)` as parameter
# defaults; B008 (no function calls in defaults) is a false positive here.
"""ReleaseMinion CLI entrypoint.

Declared in ``pyproject.toml`` as ``releaseminion = "releaseminion.cli:app"``.

Commands:

* ``collect``  -- snapshot one git ref's public surface to JSON (facts.json).
* ``drift``    -- diff two git refs and print an ordered, bounded drift report.
"""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from .collectors import _GitError, collect_ref_facts
from .config import CollectorScopeConfig
from .delta import compute_drift

app = typer.Typer(
    add_completion=False,
    help="Release Readiness and Docs-Drift Assistant (Stage 1 collectors).",
)
_console = Console()


def _repo_arg() -> typer.Option:
    return typer.Option(
        ".",
        "--repo",
        help="Path to the target git repository (the OpenMinion checkout).",
    )


@app.command()
def collect(
    ref: str = typer.Argument(..., help="Git ref to snapshot (branch, tag or SHA)."),
    repo: str = _repo_arg(),
    package_root: str = typer.Option(
        "src/openminion", "--package-root", help="Package subtree to scan."
    ),
    docs_root: str = typer.Option(
        "docs", "--docs-root", help="Docs subtree to scan for symbol references."
    ),
    out: Path | None = typer.Option(
        None, "--out", help="Write facts JSON here (default: print to stdout)."
    ),
) -> None:
    """Snapshot one git ref's public surface to structured facts."""
    try:
        facts = collect_ref_facts(
            repo, ref, package_root=package_root, docs_root=docs_root
        )
    except _GitError as exc:
        _console.print(f"[red]git error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    payload = facts.model_dump_json(indent=2)
    if out is not None:
        out.write_text(payload + "\n", encoding="utf-8")
        _console.print(f"[green]wrote[/green] {out} "
                       f"({len(facts.public_exports)} exports, "
                       f"{len(facts.cli_subcommands)} subcommands, "
                       f"{len(facts.cli_flags)} flags, "
                       f"{len(facts.doc_symbol_refs)} doc refs)")
    else:
        typer.echo(payload)


@app.command()
def drift(
    base: str = typer.Argument(..., help="Base git ref (the older side)."),
    head: str = typer.Argument(..., help="Head git ref (the newer side)."),
    repo: str = _repo_arg(),
    package_root: str = typer.Option("src/openminion", "--package-root"),
    docs_root: str = typer.Option("docs", "--docs-root"),
    max_findings: int = typer.Option(
        10, "--max-findings", min=1, max=50, help="Cap on reported findings (1-50)."
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Emit the report as JSON instead of a table."
    ),
) -> None:
    """Diff two git refs and report ordered, bounded public-surface drift."""
    scope = CollectorScopeConfig(max_findings=max_findings)
    try:
        base_facts = collect_ref_facts(
            repo, base, package_root=package_root, docs_root=docs_root
        )
        head_facts = collect_ref_facts(
            repo, head, package_root=package_root, docs_root=docs_root
        )
    except _GitError as exc:
        _console.print(f"[red]git error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    report = compute_drift(base_facts, head_facts, max_findings=scope.max_findings)

    if as_json:
        typer.echo(report.model_dump_json(indent=2))
        return

    if not report.findings:
        _console.print(
            f"[green]no drift[/green] between {base} and {head} "
            "on the scanned surfaces."
        )
        return

    table = Table(title=f"Drift {base} -> {head}")
    table.add_column("Surface")
    table.add_column("Change")
    table.add_column("Symbol")
    for f in report.findings:
        color = "red" if f.change == "removed" else "green"
        table.add_row(f.surface, f"[{color}]{f.change}[/{color}]", f.symbol)
    _console.print(table)

    shown = len(report.findings)
    if report.truncated:
        _console.print(
            f"[yellow]showing {shown} of {report.total_before_cap} findings "
            f"(capped at {scope.max_findings})[/yellow]"
        )
    else:
        _console.print(f"{shown} finding(s).")


@app.command()
def verdict(
    base: str = typer.Argument(..., help="Base git ref (the older side)."),
    head: str = typer.Argument(..., help="Head git ref (the newer side)."),
    repo: str = _repo_arg(),
    package_root: str = typer.Option("src/openminion", "--package-root"),
    docs_root: str = typer.Option("docs", "--docs-root"),
    max_findings: int = typer.Option(
        10, "--max-findings", min=1, max=50, help="Cap on findings sent to the model (1-50)."
    ),
    agent_id: str = typer.Option(
        "releaseminion", "--agent", help="OpenMinion profile id to reason with."
    ),
    verify: bool = typer.Option(
        False, "--verify", help="Run a bounded subagent cross-check of the verdict."
    ),
    max_model_requests: int = typer.Option(
        8, "--max-model-requests", min=1, max=30,
        help="Cap on agent runs this command may make (1-30).",
    ),
    as_json: bool = typer.Option(False, "--json", help="Emit the verdict as JSON."),
) -> None:
    """Full pipeline: collect both refs, diff, then a model readiness verdict."""
    from .agent import ModelRequestBudgetError, assess_readiness

    scope = CollectorScopeConfig(
        max_findings=max_findings, max_model_requests=max_model_requests
    )
    try:
        base_facts = collect_ref_facts(
            repo, base, package_root=package_root, docs_root=docs_root
        )
        head_facts = collect_ref_facts(
            repo, head, package_root=package_root, docs_root=docs_root
        )
    except _GitError as exc:
        _console.print(f"[red]git error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    report = compute_drift(base_facts, head_facts, max_findings=scope.max_findings)

    # Import failure modes lazily so the collectors/CLI don't hard-depend on the
    # openminion runtime just to show help.
    from openminion import AgentOutputValidationError, ProviderError

    try:
        result = assess_readiness(
            report,
            agent_id=agent_id,
            verify=verify,
            max_model_requests=scope.max_model_requests,
        )
    except ModelRequestBudgetError as exc:
        _console.print(f"[red]budget exceeded:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    except AgentOutputValidationError as exc:
        _console.print(
            "[yellow]model returned non-schema output[/yellow] "
            "(a real model-behavior signal, not a crash):"
        )
        _console.print(exc.raw_text)
        raise typer.Exit(code=2) from exc
    except ProviderError as exc:
        _console.print(f"[red]provider error:[/red] {exc.code}: {exc.message}")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(result.model_dump_json(indent=2))
        return

    color = {"go": "green", "caution": "yellow", "no-go": "red"}.get(
        result.decision.lower(), "white"
    )
    _console.print(f"Decision: [{color}]{result.decision.upper()}[/{color}]")
    _console.print(f"Summary: {result.summary}")
    if result.breaking_changes:
        _console.print("Breaking changes:")
        for item in result.breaking_changes:
            _console.print(f"  - {item}")
    if result.doc_drift:
        _console.print("Doc drift:")
        for item in result.doc_drift:
            _console.print(f"  - {item}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
