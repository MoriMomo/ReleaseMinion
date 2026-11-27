from releaseminion.collectors import collect_ref_facts
from releaseminion.crosscheck import collect_doc_texts, cross_check
from releaseminion.delta import compute_drift
from releaseminion.demo_repo import make_demo_repo


def test_demo_repo_has_real_looking_drift(tmp_path):
    repo = str(make_demo_repo(tmp_path / "demo"))
    base = collect_ref_facts(repo, "v1.0.0", package_root="src/acme_sdk")
    head = collect_ref_facts(repo, "v1.1.0", package_root="src/acme_sdk")
    report = compute_drift(base, head, max_findings=50)
    found = {(d.kind, d.symbol) for d in cross_check(report, head, collect_doc_texts(repo, "v1.1.0"))}
    assert ("stale_doc_ref", "connect_legacy") in found
    assert ("stale_doc_ref", "--timeout") in found
    assert ("undocumented_surface", "stream_events") in found


def test_demo_repo_is_idempotent(tmp_path):
    first = make_demo_repo(tmp_path / "demo")
    assert make_demo_repo(tmp_path / "demo") == first


def test_demo_repo_refuses_to_delete_a_foreign_folder(tmp_path):
    """Review Important 4: never rmtree a real checkout passed by mistake."""
    import pytest

    real = tmp_path / "real-checkout"
    real.mkdir()
    (real / "precious.txt").write_text("work", encoding="utf-8")
    with pytest.raises(ValueError, match="not a ReleaseMinion demo repo"):
        make_demo_repo(real)
    assert (real / "precious.txt").exists()
