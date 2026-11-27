from releaseminion.collectors import collect_ref_facts
from releaseminion.crosscheck import collect_doc_texts, cross_check, find_mentions
from releaseminion.delta import compute_drift


def _run(repo):
    repo = str(repo)
    base = collect_ref_facts(repo, "v1", package_root="src/pkg")
    head = collect_ref_facts(repo, "v2", package_root="src/pkg")
    report = compute_drift(base, head, max_findings=50)
    docs = collect_doc_texts(repo, "v2")
    return report, head, docs


def _by_symbol(findings):
    return {f.symbol: f for f in findings}


def test_stale_export_ref_located(tiny_repo):
    report, head, docs = _run(tiny_repo)
    f = _by_symbol(cross_check(report, head, docs))["old_fn"]
    assert f.kind == "stale_doc_ref"
    assert [(h.path, h.line) for h in f.hits] == [("docs/guide.md", 3)]


def test_stale_flag_ref_located(tiny_repo):
    report, head, docs = _run(tiny_repo)
    f = _by_symbol(cross_check(report, head, docs))["--old-flag"]
    assert f.kind == "stale_doc_ref"
    assert [(h.path, h.line) for h in f.hits] == [("docs/guide.md", 5)]


def test_flag_prefix_not_matched():
    docs = {"docs/a.md": "use --old-flag-extra here\n"}
    assert find_mentions(docs, "cli_flag", "--old-flag") == []


def test_undocumented_with_candidate(tiny_repo):
    report, head, docs = _run(tiny_repo)
    f = _by_symbol(cross_check(report, head, docs))["--new-flag"]
    assert f.kind == "undocumented_surface"
    assert f.hits == []
    assert f.candidate_doc == "docs/guide.md"


def test_readme_and_changelog_scanned(tiny_repo):
    docs = collect_doc_texts(str(tiny_repo), "v2")
    assert "README.md" in docs
    assert "docs/guide.md" in docs


def test_existing_drift_unchanged(tiny_repo):
    report, head, docs = _run(tiny_repo)
    before = report.model_dump_json()
    cross_check(report, head, docs)
    assert report.model_dump_json() == before
