import json

from releaseminion.scrub import scrub


def test_scrub_removes_home_and_keys(tmp_path):
    home = "C:\\Users\\someone"
    run = tmp_path / "run"
    run.mkdir()
    (run / "bundle.json").write_text(json.dumps({
        "repo": home + "\\proj\\openminion-dev",
        "note": "key sk-ABCDEF1234567890 and secret-value-xyz",
        "posix": "C:/Users/someone/proj",
    }), encoding="utf-8")
    (run / "DRIFT_REPORT.md").write_text(f"repo {home}\\proj\n", encoding="utf-8")
    out = tmp_path / "out"
    scrub(run, out, home=home, secrets=["secret-value-xyz"])
    text = "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    assert "someone" not in text
    assert "sk-ABCDEF" not in text
    assert "secret-value-xyz" not in text
    assert json.loads((out / "bundle.json").read_text(encoding="utf-8"))["repo"] == "~\\proj\\openminion-dev"


def test_scrub_redacts_extra_paths_like_workspace(tmp_path):
    """Review Important 3: repos outside the home folder leaked their full path."""
    run = tmp_path / "run"
    run.mkdir()
    (run / "bundle.json").write_text(json.dumps({"repo": r"D:\work\me\proj\repo"}), encoding="utf-8")
    out = tmp_path / "out"
    scrub(run, out, home=r"C:\Users\x", secrets=[], extra_paths=[r"D:\work\me\proj"])
    assert json.loads((out / "bundle.json").read_text(encoding="utf-8"))["repo"] == r"<workspace>\repo"
