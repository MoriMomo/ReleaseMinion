import pytest
from pydantic import ValidationError

from releaseminion.collectors import collect_ref_facts
from releaseminion.crosscheck import collect_doc_texts, cross_check
from releaseminion.delta import compute_drift
from releaseminion.schemas import FindingVerdict, build_items


def _items(repo):
    repo = str(repo)
    base = collect_ref_facts(repo, "v1", package_root="src/pkg")
    head = collect_ref_facts(repo, "v2", package_root="src/pkg")
    report = compute_drift(base, head, max_findings=50)
    return build_items(report, cross_check(report, head, collect_doc_texts(repo, "v2")))


def test_build_items_ids_stable(tiny_repo):
    first = [(i.finding_id, i.symbol) for i in _items(tiny_repo)]
    second = [(i.finding_id, i.symbol) for i in _items(tiny_repo)]
    assert first == second
    assert first[0][0] == "F01"


def test_build_items_attaches_hits(tiny_repo):
    old_fn = next(i for i in _items(tiny_repo) if i.symbol == "old_fn")
    assert old_fn.kind == "stale_doc_ref"
    assert [h.path for h in old_fn.hits] == ["docs/guide.md"]


def test_verdict_literal_rejects_unknown():
    with pytest.raises(ValidationError):
        FindingVerdict(finding_id="F01", verdict="MAYBE", reason="x")


def test_model_outputs_require_their_lists():
    """Regression: a reply with the wrong keys must fail, not parse as empty."""
    from releaseminion.schemas import AnalysisResult, VerifierReport

    with pytest.raises(ValidationError):
        AnalysisResult.model_validate({"items": [{"id": "F01"}]})
    with pytest.raises(ValidationError):
        VerifierReport.model_validate({"verdicts": []})


def test_build_items_skips_doc_symbol_ref_findings():
    from releaseminion.delta import DriftReport, Finding

    report = DriftReport(base_ref="b", head_ref="h", findings=[
        Finding(surface="public_export", change="removed", symbol="x", severity=3),
        Finding(surface="doc_symbol_ref", change="removed", symbol="x", severity=1)])
    assert [(i.finding_id, i.surface) for i in build_items(report, [])] == [("F01", "public_export")]
