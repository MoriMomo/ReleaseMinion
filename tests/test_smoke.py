from releaseminion.collectors import collect_ref_facts
from releaseminion.delta import compute_drift


def test_tiny_repo_drift(tiny_repo):
    repo = str(tiny_repo)
    base = collect_ref_facts(repo, "v1", package_root="src/pkg")
    head = collect_ref_facts(repo, "v2", package_root="src/pkg")
    report = compute_drift(base, head, max_findings=50)
    got = {(f.surface, f.change, f.symbol) for f in report.findings}
    assert ("public_export", "removed", "old_fn") in got
    assert ("public_export", "added", "new_fn") in got
    assert ("cli_flag", "removed", "--old-flag") in got
    assert ("cli_flag", "added", "--new-flag") in got
