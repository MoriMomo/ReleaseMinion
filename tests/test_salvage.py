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


def test_salvage_unwraps_leaked_respond_envelope_and_doc_edits_alias():
    """Live shape #3 (F-015): brain 'respond' tool-call envelope leaked as text."""
    import json as _json

    inner = {"items": [{"finding_id": "F01", "user_facing": True, "severity": "high",
                        "note": "n", "doc_edits": [{"path": "README.md", "line": 6,
                                                    "old_text": "from acme_sdk import connect_legacy",
                                                    "new_text": "from acme_sdk import connect"}]}]}
    raw = "releaseminion: " + _json.dumps({"tool_calls": [{"name": "respond", "arguments": {
        "answer": _json.dumps(inner), "task_update": {"operation": "start"}}}]})
    result = salvage_analysis(raw)
    (edit,) = result.edits
    assert (edit.target_file, edit.finding_id, edit.rationale) == ("README.md", "F01", "")
    assert result.assessments[0].severity == "high"


def test_salvage_unwraps_bare_answer_object():
    """When the outer envelope is not valid JSON, the first parseable object is
    the 'arguments' dict: {"answer": "<json>", "task_update": {...}}."""
    import json as _json

    inner = {"assessments": [{"finding_id": "F01", "user_facing": True,
                              "severity": "low", "note": "n"}]}
    raw = 'x: {"tool_calls":[{"name":"respond","arguments":' + _json.dumps(
        {"answer": _json.dumps(inner), "task_update": {}}) + "]  <- broken outer"
    assert salvage_analysis(raw).assessments[0].finding_id == "F01"


def test_salvage_any_list_of_finding_objects():
    """Live shape #4: top-level key 'findings' (any key holding finding_id dicts)."""
    raw = ('releaseminion: {"findings":[{"finding_id":"F01","user_facing":true,'
           '"severity":"high","note":"n","edits":[{"path":"README.md","old_text":"a",'
           '"new_text":"b"}]}]}')
    result = salvage_analysis(raw)
    assert result.edits[0].target_file == "README.md"


def test_salvage_verifier_collects_nested_edit_verdicts():
    """Review Important 2: a nested REJECT must not vanish (-> accepted unverified)."""
    raw = ('{"findings":[{"finding_id":"F01","verdict":"CONFIRMED","reason":"ok",'
           '"edits":[{"edit_id":"E01","verdict":"REJECT","reason":"wrong"}]}]}')
    report = salvage_verifier(raw)
    assert [(e.edit_id, e.verdict) for e in report.edits] == [("E01", "REJECT")]
