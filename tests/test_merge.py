from releaseminion.crosscheck import DocHit
from releaseminion.merge import merge
from releaseminion.schemas import (
    AnalysisItem,
    AnalysisResult,
    ChangelogEntry,
    DocEdit,
    EditVerdict,
    FindingAssessment,
    FindingVerdict,
    VerifierReport,
)


def _items():
    hit = DocHit(path="docs/guide.md", line=3, text="Call `old_fn`")
    return [
        AnalysisItem(finding_id="F01", surface="public_export", change="removed",
                     symbol="old_fn", kind="stale_doc_ref", hits=[hit]),
        AnalysisItem(finding_id="F02", surface="cli_flag", change="added",
                     symbol="--new-flag", kind="undocumented_surface",
                     candidate_doc="docs/cli.md"),
    ]


def _edit(edit_id, finding_id, target="docs/guide.md"):
    return DocEdit(edit_id=edit_id, finding_id=finding_id, target_file=target,
                   old_text="x", new_text="y", rationale="r")


def _analysis(edits):
    return AnalysisResult(
        assessments=[
            FindingAssessment(finding_id="F01", user_facing=True, severity="high", note=""),
            FindingAssessment(finding_id="F02", user_facing=True, severity="medium", note=""),
        ],
        edits=edits,
        changelog=[ChangelogEntry(finding_id="F01", text="Removed old_fn"),
                   ChangelogEntry(finding_id="F02", text="Added --new-flag")],
    )


def _ids(edits):
    return [e.edit_id for e in edits]


def test_rejected_finding_drops_edits():
    v = VerifierReport(edits=[], findings=[FindingVerdict(finding_id="F01", verdict="REJECTED", reason="internal")])
    m = merge(_items(), _analysis([_edit("E1", "F01")]), v)
    assert _ids(m.accepted_edits) == []
    assert "E1" in m.dropped and "F01" in m.dropped
    assert [c.finding_id for c in m.changelog] == ["F02"]


def test_rejected_edit_keeps_finding():
    v = VerifierReport(
        findings=[FindingVerdict(finding_id="F01", verdict="CONFIRMED", reason="")],
        edits=[EditVerdict(edit_id="E1", verdict="REJECT", reason="wrong wording")],
    )
    m = merge(_items(), _analysis([_edit("E1", "F01")]), v)
    assert _ids(m.accepted_edits) == []
    assert m.dropped["E1"] == "verifier: wrong wording"
    assert "F01" not in m.dropped


def test_downgrade_lowers_severity():
    v = VerifierReport(edits=[], findings=[FindingVerdict(finding_id="F01", verdict="DOWNGRADED", reason="minor")])
    m = merge(_items(), _analysis([]), v)
    assert {a.finding_id: a.severity for a in m.assessments}["F01"] == "medium"


def test_missing_verdict_is_unverified():
    m = merge(_items(), _analysis([_edit("E1", "F01")]), VerifierReport(findings=[], edits=[]))
    assert _ids(m.accepted_edits) == ["E1"]
    assert "E1" in m.unverified and "F01" in m.unverified


def test_unknown_ids_ignored():
    v = VerifierReport(
        findings=[FindingVerdict(finding_id="F99", verdict="REJECTED", reason="")],
        edits=[EditVerdict(edit_id="E99", verdict="REJECT", reason="")],
    )
    m = merge(_items(), _analysis([_edit("E1", "F01")]), v)
    assert _ids(m.accepted_edits) == ["E1"]


def test_edit_outside_findings_dropped():
    m = merge(_items(), _analysis([_edit("E1", "F01", "docs/other.md"),
                                   _edit("E2", "F02", "docs/cli.md")]), None)
    assert _ids(m.accepted_edits) == ["E2"]
    assert m.dropped["E1"] == "target not in findings"


def test_edit_path_traversal_dropped():
    m = merge(_items(), _analysis([_edit("E1", "F01", "../docs/guide.md"),
                                   _edit("E2", "F01", "C:/x/guide.md")]), None)
    assert _ids(m.accepted_edits) == []
    assert m.dropped["E1"] == "unsafe path"
    assert m.dropped["E2"] == "unsafe path"
