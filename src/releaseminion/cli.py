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


@app.command()
def analyze(
    base: str = typer.Argument(..., help="Base git ref (the older side)."),
    head: str = typer.Argument(..., help="Head git ref (the newer side)."),
    repo: str = _repo_arg(),
    package_root: str = typer.Option("src/openminion", "--package-root"),
    docs_root: str = typer.Option("docs", "--docs-root"),
    max_findings: int = typer.Option(10, "--max-findings", min=1, max=50),
    max_model_requests: int = typer.Option(
        16, "--max-model-requests", min=1, max=30,
        help="Cap on agent runs. Items go in batches of 4; worst case per batch: "
        "analyst + JSON repair = 2, with --verify + verifier + fallback = 4. "
        "Model calls inside a run are measured, not capped.",
    ),
    agent_id: str = typer.Option("releaseminion", "--agent"),
    verify: bool = typer.Option(False, "--verify", help="Run the verifier subagent."),
    out: Path = typer.Option(Path("artifacts"), "--out", help="Artifacts root folder."),
    as_json: bool = typer.Option(False, "--json", help="Print merged result as JSON."),
) -> None:
    """Find code-vs-docs drift, draft fixes with the agent, verify, write artifacts."""
    from openminion import AgentOutputValidationError, ProviderError, TurnTimeoutError

    from . import agent as _agent
    from .artifacts import write_run
    from .pipeline import analyze_run, findings_table, prepare_run

    scope = CollectorScopeConfig(
        max_findings=max_findings, max_model_requests=max_model_requests
    )
    try:
        bundle = prepare_run(repo, base, head, package_root=package_root,
                             docs_root=docs_root, max_findings=scope.max_findings)
    except _GitError as exc:
        _console.print(f"[red]git error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    run_id, items = bundle.run_id, bundle.items

    try:
        bundle = analyze_run(bundle, package_root=package_root, docs_root=docs_root,
                             agent_id=agent_id, verify=verify,
                             max_model_requests=scope.max_model_requests)
    except _agent.ModelRequestBudgetError as exc:
        _console.print(f"[red]budget exceeded:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    except TurnTimeoutError as exc:
        _console.print(f"[red]agent run timed out:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    except AgentOutputValidationError as exc:
        failed = out / run_id
        failed.mkdir(parents=True, exist_ok=True)
        (failed / "failed_reply.txt").write_text(exc.raw_text or "", encoding="utf-8")
        _console.print("[yellow]model returned non-schema output:[/yellow]")
        _console.print(exc.raw_text)
        _console.print(f"Full reply saved: {failed / 'failed_reply.txt'}")
        raise typer.Exit(code=2) from exc
    except ProviderError as exc:
        _console.print(f"[red]provider error:[/red] {exc.code}: {exc.message}")
        raise typer.Exit(code=1) from exc

    run_dir = out / run_id
    write_run(run_dir, bundle)

    if as_json:
        typer.echo(bundle.merged.model_dump_json(indent=2))
        return
    if not items:
        _console.print(f"[green]no drift[/green] between {base} and {head}. Run: {run_dir}")
        return
    _console.print(findings_table(bundle, f"Analysis {base} -> {head}  (run {run_id})"))
    _console.print(
        f"{len(bundle.merged.accepted_edits)} edit(s) ready, {len(bundle.merged.dropped)} dropped. "
        f"Artifacts: {run_dir}"
    )


@app.command()
def apply(
    run_id: str = typer.Option(..., "--run-id", help="Run id printed by analyze."),
    repo: str = _repo_arg(),
    agent_id: str = typer.Option("releaseminion", "--agent"),
    max_model_requests: int = typer.Option(8, "--max-model-requests", min=1, max=30),
    out: Path = typer.Option(Path("artifacts"), "--out", help="Artifacts root folder."),
) -> None:
    """Apply a run's verified edits, approving each exact diff interactively."""
    import json

    from openminion import ProviderError

    from .applier import ApplyError, run_apply

    run_dir = out / run_id
    if not (run_dir / "bundle.json").exists():
        _console.print(f"[red]no run found:[/red] {run_dir}")
        raise typer.Exit(code=1)

    def _confirm(diff: str) -> bool:
        _console.print(diff, markup=False, highlight=False)
        return typer.confirm("Apply this edit?", default=False)

    try:
        ledger, mode = run_apply(
            run_dir, repo, agent_id=agent_id, confirm=_confirm,
            max_model_requests=max_model_requests,
        )
    except ApplyError as exc:
        _console.print(f"[red]cannot apply:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    except ProviderError as exc:
        _console.print(f"[red]provider error:[/red] {exc.code}: {exc.message}")
        raise typer.Exit(code=1) from exc

    from .artifacts import load_run

    edits = [e.edit_id for e in load_run(run_dir).merged.accepted_edits]
    table = Table(title=f"Apply run {run_id}  (mode: {mode})")
    table.add_column("Edit")
    table.add_column("Result")
    for edit_id in edits:
        table.add_row(edit_id, ledger.get(edit_id, "not attempted"))
    _console.print(table)
    (run_dir / "apply-ledger.json").write_text(
        json.dumps({"mode": mode, "ledger": ledger}, indent=2), encoding="utf-8"
    )
    ok = all(ledger.get(e) in {"applied", "denied"} for e in edits)
    raise typer.Exit(code=0 if ok else 1)


from .setup_cmd import setup_cmd

app.command(name="setup")(setup_cmd)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
