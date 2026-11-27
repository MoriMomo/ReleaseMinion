import json

from releaseminion.doc_tools import (
    make_read_tools,
    read_doc_excerpt,
    read_source_symbol,
    search_docs,
)


def test_excerpt_has_line_numbers(tiny_repo):
    out = read_doc_excerpt(str(tiny_repo), "v2", "docs/guide.md", "old_fn")
    assert "3: Call `old_fn` to start, then `keep_fn`." in out


def test_excerpt_no_mention(tiny_repo):
    assert read_doc_excerpt(str(tiny_repo), "v2", "docs/guide.md", "zzz") == "no mention"


def test_source_symbol_base_vs_head(tiny_repo):
    repo = str(tiny_repo)
    assert "def old_fn" in read_source_symbol(repo, "v1", "old_fn", "src/pkg")
    assert read_source_symbol(repo, "v2", "old_fn", "src/pkg") == "not found"


def test_search_docs_hits(tiny_repo):
    hits = search_docs(str(tiny_repo), "v2", "--keep-flag")
    assert [(h.path, h.line) for h in hits] == [("docs/guide.md", 5)]


def test_excerpt_bounded(tiny_repo):
    out = read_doc_excerpt(str(tiny_repo), "v2", "docs/guide.md", "`", max_chars=40)
    assert len(out) <= 40


def test_invalid_path_rejected(tiny_repo):
    repo = str(tiny_repo)
    assert read_doc_excerpt(repo, "v2", "../secret.md", "x") == "invalid path"
    assert read_doc_excerpt(repo, "v2", "C:/secret.md", "x") == "invalid path"


def test_make_read_tools_returns_three_decorated(tiny_repo):
    tools = make_read_tools(str(tiny_repo), "v1", "v2", "src/pkg", "docs")
    names = [t.tool_decl.name for t in tools]
    assert names == ["doc_excerpt", "source_symbol", "doc_search"]
    doc_search = tools[2]
    assert json.loads(doc_search("--keep-flag"))[0]["path"] == "docs/guide.md"
    assert "def old_fn" in tools[1]("old_fn", "base")
