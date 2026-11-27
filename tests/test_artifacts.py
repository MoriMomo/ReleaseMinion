from releaseminion.artifacts import RunBundle, load_run, new_run_id, write_run
from releaseminion.delta import DriftReport
from releaseminion.merge import MergedResult
from releaseminion.schemas import AnalysisResult


def test_run_id_format():
    run_id = new_run_id()
    stamp, suffix = run_id.split("-")
    assert len(stamp) == 16 and stamp.endswith("Z") and stamp[8] == "T"
    assert len(suffix) == 4


def test_run_roundtrip(tmp_path):
    bundle = RunBundle(
        run_id="20261127T000000Z-abcd", repo="r", base_ref="v1", head_ref="v2",
        head_commit="abc123", drift=DriftReport(base_ref="v1", head_ref="v2"),
        items=[], analysis=AnalysisResult(assessments=[], edits=[], changelog=[]), verifier=None,
        merged=MergedResult(), patch="", telemetry={"runs": []},
    )
    run_dir = tmp_path / bundle.run_id
    write_run(run_dir, bundle)
    assert load_run(run_dir) == bundle
    for name in ("drift.json", "analysis.json", "merged.json", "patch.diff",
                 "DRIFT_REPORT.md", "CHANGELOG_DRAFT.md", "telemetry.json"):
        assert (run_dir / name).exists(), name


def test_changelog_fills_missing_entries_deterministically():
    from releaseminion.artifacts import render_changelog_md
    from releaseminion.schemas import AnalysisItem, ChangelogEntry, FindingAssessment

    items = [
        AnalysisItem(finding_id="F01", surface="public_export", change="removed", symbol="old_fn"),
        AnalysisItem(finding_id="F02", surface="cli_flag", change="added", symbol="--new"),
        AnalysisItem(finding_id="F03", surface="public_export", change="added", symbol="_internal"),
    ]
    merged = MergedResult(
        items=items,
        assessments=[
            FindingAssessment(finding_id="F01", user_facing=True, severity="high", note=""),
            FindingAssessment(finding_id="F02", user_facing=True, severity="medium", note=""),
            FindingAssessment(finding_id="F03", user_facing=False, severity="low", note=""),
        ],
        changelog=[ChangelogEntry(finding_id="F02", text="Added `--new` to `ping`.")],
    )
    bundle = RunBundle(run_id="r", repo="r", base_ref="v1", head_ref="v2", head_commit="c",
                       drift=DriftReport(base_ref="v1", head_ref="v2"), items=items, merged=merged)
    text = render_changelog_md(bundle)
    assert "- **Breaking:** Removed public API `old_fn`." in text
    assert "- Added `--new` to `ping`." in text
    assert "_internal" not in text
