from releaseminion.salvage import salvage_analysis, salvage_verifier

# Shape DeepSeek actually returned live (prefix, per-item nesting, "file" key).
LIVE_ITEMS_SHAPE = (
    'releaseminion: \n{"items":[{"finding_id":"F01","user_facing":false,"severity":"low",'
    '"note":"internal helper","edits":[]},{"finding_id":"F03","user_facing":true,'
    '"severity":"medium","note":"new model","edits":[{"file":"docs/a.md",'
    '"old_text":"| row |","new_text":"| row |\\n| new |","rationale":"document it"}],'
    '"changelog":"Added MemoryContextSpan."}]}'
)


def test_salvage_items_shape():
    result = salvage_analysis(LIVE_ITEMS_SHAPE)
    assert [a.finding_id for a in result.assessments] == ["F01", "F03"]
    (edit,) = result.edits
    assert (edit.finding_id, edit.target_file, edit.old_text) == ("F03", "docs/a.md", "| row |")
    assert [c.text for c in result.changelog] == ["Added MemoryContextSpan."]


def test_salvage_canonical_shape_in_code_fence():
    raw = ('```json\n{"assessments":[{"finding_id":"F01","user_facing":true,'
           '"severity":"high","note":"n"}],"edits":[],"changelog":[]}\n```')
    assert salvage_analysis(raw).assessments[0].severity == "high"


def test_salvage_prose_returns_none():
    assert salvage_analysis("| ID | table | no json here |") is None
    assert salvage_analysis('{"status":"blocked_missing_input","items":[]}') is None


def test_salvage_verifier_items_shape():
    raw = ('verifier: {"items":[{"finding_id":"F01","verdict":"REJECTED","reason":"internal"}],'
           '"edits":[{"edit_id":"E01","verdict":"ACCEPT","reason":"ok"}]}')
    report = salvage_verifier(raw)
    assert report.findings[0].verdict == "REJECTED"
    assert report.edits[0].edit_id == "E01"


def test_salvage_hybrid_assessments_with_nested_edits():
    """Live shape #2: canonical 'assessments' key, but edits nested per assessment."""
    raw = ('releaseminion: {"assessments":[{"finding_id":"F01","user_facing":false,'
           '"severity":"low","note":"internal"},{"finding_id":"F03","user_facing":true,'
           '"severity":"medium","note":"n","edits":[{"file":"docs/a.md","old_text":"x",'
           '"new_text":"y","rationale":"r"}]}],"changelog":[{"finding_id":"F03","text":"Added."}]}')
    result = salvage_analysis(raw)
    assert [e.target_file for e in result.edits] == ["docs/a.md"]
    assert result.edits[0].finding_id == "F03"
    assert [c.text for c in result.changelog] == ["Added."]
