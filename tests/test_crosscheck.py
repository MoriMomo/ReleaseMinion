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


def test_candidate_doc_scales_to_large_surfaces():
    """Regression: real OpenMinion has ~6.7k exports; candidate lookup was O(n·lines)."""
    import time

    from releaseminion.collectors import RefFacts
    from releaseminion.delta import DriftReport, Finding

    exports = [f"sym_{i}" for i in range(5000)]
    docs = {f"docs/d{j}.md": "\n".join(f"Use `sym_{i}` here." for i in range(j, 5000, 40))
            for j in range(40)}
    head = RefFacts(ref="h", package_root="p", public_exports=exports + ["brand_new"])
    report = DriftReport(base_ref="b", head_ref="h", findings=[
        Finding(surface="public_export", change="added", symbol="brand_new", severity=3)])
    start = time.perf_counter()
    (finding,) = cross_check(report, head, docs)
    assert time.perf_counter() - start < 3.0
    assert finding.candidate_doc == "docs/d0.md"


def _one(surface, change, symbol, docs, head_exports=()):
    from releaseminion.collectors import RefFacts
    from releaseminion.delta import DriftReport, Finding

    head = RefFacts(ref="h", package_root="p", public_exports=list(head_exports))
    report = DriftReport(base_ref="b", head_ref="h", findings=[
        Finding(surface=surface, change=change, symbol=symbol, severity=3)])
    return cross_check(report, head, docs)


def test_changelog_history_not_stale():
    docs = {"CHANGELOG.md": "- Added `old_fn`.\n", "docs/a.md": "nothing\n"}
    assert _one("public_export", "removed", "old_fn", docs) == []


def test_changelog_mention_counts_as_documented():
    docs = {"CHANGELOG.md": "- Added `new_fn`.\n"}
    assert _one("public_export", "added", "new_fn", docs) == []


def test_changelog_never_candidate():
    docs = {"CHANGELOG.md": "`a` `b` `c`\n", "docs/api.md": "`a`\n"}
    (finding,) = _one("public_export", "added", "new_fn", docs, head_exports=["a", "b", "c"])
    assert finding.candidate_doc == "docs/api.md"


def test_existing_drift_unchanged(tiny_repo):
    report, head, docs = _run(tiny_repo)
    before = report.model_dump_json()
    cross_check(report, head, docs)
    assert report.model_dump_json() == before


def test_export_in_fenced_code_block_is_a_mention():
    docs = {"docs/a.md": "# Use\n\n```python\nfrom pkg import old_fn, keep\nold_fn\n```\n\nold_fn in prose\n"}
    hits = find_mentions(docs, "public_export", "old_fn")
    assert [h.line for h in hits] == [4, 5]
