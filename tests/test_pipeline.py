from releaseminion import agent as agent_module
from releaseminion.pipeline import analyze_run, prepare_run


def test_prepare_run_has_items_without_model(tiny_repo, monkeypatch):
    monkeypatch.setattr(agent_module, "run_analysis",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no model")))
    bundle = prepare_run(str(tiny_repo), "v1", "v2", package_root="src/pkg",
                         docs_root="docs", max_findings=10)
    assert len(bundle.items) >= 4
    assert all(isinstance(item.evidence, list) for item in bundle.items)
    assert bundle.head_commit and bundle.base_ref == "v1"


def test_analyze_run_no_items_no_model_call(tiny_repo, monkeypatch):
    def _boom(*args, **kwargs):
        raise AssertionError("run_analysis must not be called with no items")

    monkeypatch.setattr(agent_module, "run_analysis", _boom)
    bundle = prepare_run(str(tiny_repo), "v1", "v1", package_root="src/pkg",
                         docs_root="docs", max_findings=10)
    assert analyze_run(bundle, package_root="src/pkg", docs_root="docs", agent_id="a",
                       verify=True, max_model_requests=16) is bundle
