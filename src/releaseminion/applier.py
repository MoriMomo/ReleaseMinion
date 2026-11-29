"""Human-approved write path: ``@tool(dangerous=True)`` + ``approval_callback`` + read-back.

A separate applier ``Agent`` (no ``output_type``, see upstream #883) is asked to
call ``apply_doc_edit`` once per accepted edit. OpenMinion routes every call
through ``approval_callback``, which shows the exact diff and asks the human.
The tool re-validates the edit against the file on disk, writes it, and reads
it back. If the agent leaves edits unattempted (for example the SDK's entry
task-context rejection, F-008), each remaining edit goes through the very same
callback and tool directly, and the returned mode says so.
"""

from __future__ import annotations

import difflib
import subprocess
from collections.abc import Callable
from pathlib import Path

from .artifacts import load_run
from .patcher import EditError, apply_to_text, locate
from .schemas import DocEdit


class ApplyError(RuntimeError):
    """The target repo is not in a state where applying is safe."""


def _git(repo: str, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", repo, *args], check=False, capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise ApplyError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def check_preconditions(
    repo: str, head_commit: str, files: list[str], *, strict: bool = True
) -> set[str]:
    """HEAD must be the analyzed commit. Strict: any dirty target aborts.
    Non-strict: returns the dirty target files so their edits can be skipped."""
    actual = _git(repo, "rev-parse", "HEAD").strip()
    if actual != head_commit:
        raise ApplyError(
            f"repo HEAD is {actual[:12]} but the run analyzed {head_commit[:12]}; "
            "check out the analyzed commit first"
        )
    dirty_files = {f for f in files if _git(repo, "status", "--porcelain", "--", f).strip()}
    if dirty_files and strict:
        raise ApplyError("target files have uncommitted changes:\n" + "\n".join(sorted(dirty_files)))
    return dirty_files


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _write(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


def render_edit_diff(repo: str, edit: DocEdit) -> str:
    path = Path(repo) / edit.target_file
    current = _read(path)
    try:
        updated = apply_to_text(current, edit)
    except EditError as exc:
        return f"(cannot apply {edit.edit_id}: {exc})"
    return "".join(
        difflib.unified_diff(
            current.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=f"a/{edit.target_file}",
            tofile=f"b/{edit.target_file}",
        )
    )


def make_apply_tool(repo: str, edits: dict[str, DocEdit], ledger: dict[str, str]):
    from openminion import tool

    @tool(name="apply_doc_edit", dangerous=True)
    def apply_doc_edit(edit_id: str) -> str:
        """Apply one approved documentation edit by its edit_id."""
        edit = edits.get(edit_id)
        if edit is None:
            ledger[edit_id] = "unknown edit"
            return ledger[edit_id]
        if ledger.get(edit_id) == "applied":
            return "already applied"  # model repeated the id; keep the ledger truthful
        path = Path(repo) / edit.target_file
        current = _read(path)
        try:
            locate(current, edit.old_text)
        except EditError:
            ledger[edit_id] = "stale: old_text not found"
            return ledger[edit_id]
        updated = apply_to_text(current, edit)
        _write(path, updated)
        on_disk = _read(path)
        new_ok = edit.new_text.replace("\r\n", "\n") in on_disk.replace("\r\n", "\n")
        ledger[edit_id] = "applied" if on_disk == updated and new_ok else "readback_failed"
        return ledger[edit_id]

    return apply_doc_edit


def make_approval_callback(
    edits: dict[str, DocEdit],
    repo: str,
    ledger: dict[str, str],
    confirm: Callable[[str], bool],
) -> Callable[[str, dict, str], bool]:
    def approval_callback(tool_name: str, args: dict, _approval_id: str) -> bool:
        edit_id = str((args or {}).get("edit_id", ""))
        edit = edits.get(edit_id)
        if tool_name != "apply_doc_edit" or edit is None:
            return False
        if ledger.get(edit_id) == "applied":
            return False  # already written; do not prompt or overwrite the record
        header = f"{edit.edit_id} ({edit.finding_id}): {edit.rationale}\n"
        if confirm(header + render_edit_diff(repo, edit)):
            return True
        ledger[edit_id] = "denied"
        return False

    return approval_callback


# Generous: the turn includes the human reading and approving every diff.
RUN_TIMEOUT_SECONDS = 1800

_APPLIER_INSTRUCTIONS = (
    "You apply pre-reviewed documentation edits. Call the apply_doc_edit tool once "
    "for each edit_id you are given, one call at a time, then reply with one line "
    "per edit_id and its result. Do not do anything else."
)


def run_apply(
    run_dir: Path,
    repo: str,
    *,
    agent_id: str | None,
    confirm: Callable[[str], bool],
    max_model_requests: int,
    strict: bool = True,
    ledger: dict[str, str] | None = None,
) -> tuple[dict[str, str], str]:
    """Apply a run's accepted edits. Returns ``(ledger, mode)``.

    ``strict=False`` (used by ``check``): edits whose target file has local
    changes are skipped one by one instead of aborting the whole run.
    """
    from .agent import ModelRequestBudgetError

    bundle = load_run(run_dir)
    edits = {e.edit_id: e for e in bundle.merged.accepted_edits}
    if not edits:
        return {}, "nothing_to_apply"
    dirty = check_preconditions(
        repo, bundle.head_commit, sorted({e.target_file for e in edits.values()}), strict=strict
    )
    # A caller-owned ledger survives a crash or Ctrl+C mid-run (check writes it).
    ledger = ledger if ledger is not None else {}
    ledger.update({
        edit_id: "skipped: file has local changes"
        for edit_id, edit in edits.items() if edit.target_file in dirty
    })
    edits = {edit_id: edit for edit_id, edit in edits.items() if edit_id not in ledger}
    if not edits:
        return ledger, "all_skipped"
    if max_model_requests < 1:
        raise ModelRequestBudgetError("apply needs 1 agent run")

    import openminion

    apply_tool = make_apply_tool(repo, edits, ledger)
    callback = make_approval_callback(edits, repo, ledger, confirm)
    mode = "agent"
    try:
        with openminion.Agent(
            agent_id=agent_id,
            name="applier",
            instructions=_APPLIER_INSTRUCTIONS,
            tools=[apply_tool],
            forced_tools=["apply_doc_edit"],
            session_id=f"releaseminion-{bundle.run_id}",
        ) as applier:
            # Human review time is spent inside the turn (the approval callback
            # blocks), so the SDK's 90 s default would cancel a slow reader.
            applier.run(
                "Apply these edit_ids: " + ", ".join(edits),
                approval_callback=callback,
                timeout_seconds=RUN_TIMEOUT_SECONDS,
            )
    except openminion.ProviderError:
        mode = "provider_error"
    except openminion.TurnTimeoutError:
        mode = "turn_timeout"

    remaining = [edit_id for edit_id in edits if edit_id not in ledger]
    if remaining:
        mode = "agent+direct_fallback" if mode == "agent" else mode + "+direct_fallback"
        for edit_id in remaining:
            if callback("apply_doc_edit", {"edit_id": edit_id}, "direct-fallback"):
                apply_tool(edit_id)
    return ledger, mode
