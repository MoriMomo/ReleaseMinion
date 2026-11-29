# ruff: noqa: B008
"""``releaseminion check``: one command to find docs drift since the last release
and review/apply AI-drafted fixes inline."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console

from .collectors import _git, _GitError

_console = Console()


def _fail(message: str, exc: BaseException, debug: bool) -> None:
    if debug:
        raise exc
    _console.print(message, style="red", markup=False, highlight=False)
    raise typer.Exit(code=1) from exc


def _unexpected(exc: BaseException, debug: bool) -> None:
    _fail(f"Unexpected error: {type(exc).__name__}: {exc}  (re-run with --debug for details)",
          exc, debug)


def _print_offline_findings(bundle) -> None:
    for item in bundle.items:
        where = ", ".join(f"{h.path}:{h.line}" for h in item.hits)
        if not where and item.candidate_doc:
            where = f"not documented (suggested: {item.candidate_doc})"
        elif not where:
            where = "not documented" if item.change == "added" else "no doc mentions"
        _console.print(f"  {item.finding_id}  {item.change:<7} {item.surface:<14} "
                       f"{item.symbol}  —  {where}")


def check(
    base: str = typer.Argument(None, help="Older ref (default: the last release tag)."),
    head: str = typer.Argument("HEAD", help="Newer ref (default: HEAD)."),
    repo: Path = typer.Option(None, "--repo", help="Repository (default: the current one)."),
    package_root: str = typer.Option(None, "--package-root", help="Package folder (auto-detected)."),
    docs_root: str = typer.Option(None, "--docs-root", help="Docs folder (auto-detected)."),
    verify: bool = typer.Option(True, "--verify/--no-verify", help="Second-opinion verifier agent."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Report and save the patch; never write."),
    max_findings: int = typer.Option(10, "--max-findings", min=1, max=50),
    max_model_requests: int = typer.Option(16, "--max-model-requests", min=1, max=30),
    debug: bool = typer.Option(False, "--debug", help="Show full tracebacks."),
) -> None:
    """Find docs that no longer match your code since the last release, and fix them."""
    from openminion import AgentOutputValidationError, ProviderError, TurnTimeoutError

    from .agent import ModelRequestBudgetError
    from .applier import ApplyError, run_apply
    from .artifacts import write_run
    from .detect import (
        DetectError,
        default_base,
        detect_docs_root,
        detect_package_root,
        ensure_dir,
        ensure_excluded,
        ensure_ref,
        repo_root,
    )
    from .pipeline import analyze_run, findings_table, prepare_run
    from .review import InlineReview
    from .userconfig import activate, is_ai_configured, load_user_config

    cfg = load_user_config()
    activate(cfg)
    try:
        root = repo_root(repo or Path.cwd())
        repo_s = str(root)
        ensure_ref(repo_s, head)
        base = base or default_base(repo_s, head)
        ensure_ref(repo_s, base)
        if package_root:
            ensure_dir(repo_s, head, package_root, "--package-root")
        if docs_root:
            ensure_dir(repo_s, head, docs_root, "--docs-root")
        package_root = package_root or detect_package_root(repo_s, head)
        docs_root = docs_root or detect_docs_root(repo_s, head)
        bundle = prepare_run(repo_s, base, head, package_root=package_root,
                             docs_root=docs_root, max_findings=max_findings)
    except DetectError as exc:
        _fail(str(exc), exc, debug)
    except _GitError as exc:
        _fail(f"git error: {exc}", exc, debug)
    except Exception as exc:  # noqa: BLE001 - never a traceback for users
        _unexpected(exc, debug)

    run_dir = root / ".releaseminion" / "runs" / bundle.run_id
    ensure_excluded(repo_s)

    if not bundle.items:
        write_run(run_dir, bundle)
        _console.print(f"[green]No docs drift found since {base}.[/green]")
        return

    if not is_ai_configured(cfg):
        write_run(run_dir, bundle)
        _console.print(f"Found {len(bundle.items)} docs problem(s) since {base} "
                       f"(package {package_root}):")
        _print_offline_findings(bundle)
        _console.print("Run [bold]releaseminion setup[/bold] to get AI-drafted fixes.")
        return

    try:
        bundle = analyze_run(bundle, package_root=package_root, docs_root=docs_root,
                             agent_id="releaseminion", verify=verify,
                             max_model_requests=max_model_requests)
    except ProviderError as exc:
        if exc.code == "AUTH_ERROR":
            _fail("The AI provider rejected your key — run releaseminion setup.", exc, debug)
        _fail(f"AI provider error ({exc.code}): {exc.message}", exc, debug)
    except TurnTimeoutError as exc:
        _fail("The AI took too long; try again or use --max-findings 5.", exc, debug)
    except ModelRequestBudgetError as exc:
        _fail(f"{exc} (raise --max-model-requests)", exc, debug)
    except AgentOutputValidationError as exc:
        run_dir.mkdir(parents=True, exist_ok=True)
        saved = run_dir / "failed_reply.txt"
        saved.write_text(exc.raw_text or "", encoding="utf-8")
        _fail(f"The AI returned an unreadable answer; saved to {saved}. Try again.", exc, debug)
    except Exception as exc:  # noqa: BLE001
        _unexpected(exc, debug)

    write_run(run_dir, bundle)
    fixes = bundle.merged.accepted_edits
    _console.print(f"Found {len(bundle.items)} docs problem(s) since {base}; "
                   f"{len(fixes)} fix(es) ready.")
    _console.print(findings_table(bundle, f"{base} -> {head}"))

    checked_out = _git(repo_s, "rev-parse", "HEAD").strip()
    if not fixes or dry_run or bundle.head_commit != checked_out:
        _console.print(f"Patch: {run_dir / 'patch.diff'}")
        if bundle.head_commit != checked_out and fixes:
            _console.print(f"Fixes were drafted for {head}; check it out and re-run to apply.")
        return

    review = InlineReview(console=_console)
    ledger: dict[str, str] = {}  # owned here so a crash or Ctrl+C keeps the record
    mode, failure = "interrupted", None
    try:
        ledger_out, mode = run_apply(run_dir, repo_s, agent_id="releaseminion", confirm=review,
                                     max_model_requests=max_model_requests, strict=False,
                                     ledger=ledger)
        ledger = ledger_out
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001
        failure = exc
    finally:
        (run_dir / "apply-ledger.json").write_text(
            json.dumps({"mode": mode, "ledger": ledger}, indent=2), encoding="utf-8"
        )
        _print_apply_summary(fixes, ledger)
    if failure is not None:
        if isinstance(failure, ApplyError):
            _fail(str(failure), failure, debug)
        if isinstance(failure, (KeyboardInterrupt, typer.Abort)):
            _fail("Stopped.", failure, debug)
        _unexpected(failure, debug)


def _print_apply_summary(fixes, ledger: dict[str, str]) -> None:
    applied = [e for e in fixes if ledger.get(e.edit_id) == "applied"]
    _console.print(f"Applied {len(applied)}, skipped {len(fixes) - len(applied)}.")
    for edit in fixes:
        status = ledger.get(edit.edit_id, "not attempted")
        if status not in {"applied", "denied"}:
            _console.print(f"  {edit.edit_id} {edit.target_file}: {status}", markup=False)
    if applied:
        files = " ".join(f'"{f}"' if " " in f else f for f in sorted({e.target_file for e in applied}))
        _console.print(f"Review with: git diff   Undo with: git checkout -- {files}", markup=False)
