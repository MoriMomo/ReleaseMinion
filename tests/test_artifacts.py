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
