import pytest

from releaseminion.patcher import EditError, apply_to_text, build_patch, locate
from releaseminion.schemas import DocEdit


def _edit(old, new, target="docs/guide.md", edit_id="E1"):
    return DocEdit(
        edit_id=edit_id, finding_id="F01", target_file=target,
        old_text=old, new_text=new, rationale="r",
    )


def test_single_match_replaced():
    assert apply_to_text("a old_fn b\n", _edit("old_fn", "new_fn")) == "a new_fn b\n"


def test_zero_matches_rejected():
    with pytest.raises(EditError, match="not found"):
        locate("nothing here\n", "old_fn")


def test_multiple_matches_rejected():
    with pytest.raises(EditError, match="matches 2 times"):
        locate("old_fn and old_fn\n", "old_fn")


def test_crlf_file_lf_old_text():
    text = "# Guide\r\n\r\nCall `old_fn`\r\nto start.\r\n"
    out = apply_to_text(text, _edit("Call `old_fn`\nto start.", "Call `new_fn`\nto begin."))
    assert out == "# Guide\r\n\r\nCall `new_fn`\r\nto begin.\r\n"
    assert "\n" not in out.replace("\r\n", "")


def test_utf8_preserved():
    out = apply_to_text("résumé ✓ old_fn\n", _edit("old_fn", "new_fn"))
    assert out == "résumé ✓ new_fn\n"


def test_patch_two_files():
    files = {"docs/guide.md": "use old_fn\n", "README.md": "see old_fn\n"}
    edits = [
        _edit("use old_fn", "use new_fn", "docs/guide.md", "E1"),
        _edit("see old_fn", "see new_fn", "README.md", "E2"),
        _edit("missing", "x", "README.md", "E3"),
    ]
    patch, rejected = build_patch(edits, files)
    assert "--- a/docs/guide.md" in patch
    assert "--- a/README.md" in patch
    assert "+use new_fn" in patch
    assert set(rejected) == {"E3"}
