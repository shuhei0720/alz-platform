from __future__ import annotations

import pytest

from alzportal.documents import Library

pytestmark = pytest.mark.req("FR-PRT-10")


def test_index_lists_every_document_once(library: Library) -> None:
    index = library.index()
    ids = [entry["id"] for entry in index]

    assert ids == sorted(set(ids))
    assert {"REQ-001", "DES-001", "DES-007", "OPS-001"} <= set(ids)
    assert "body" not in index[0]


def test_kind_follows_the_identifier(library: Library) -> None:
    kinds = {entry["id"].split("-")[0]: entry["kind"] for entry in library.index()}

    assert kinds == {
        "ADR": "decision",
        "DES": "design",
        "GUIDE": "guide",
        "OPS": "operations",
        "REQ": "requirements",
    }


def test_every_kind_of_document_has_a_name(library: Library) -> None:
    """文書の種類を増やしたら、ポータルでの分け方も決める。"""
    assert "other" not in {entry["kind"] for entry in library.index()}


def test_document_carries_its_text_and_place(library: Library) -> None:
    entry = library.get("DES-007")

    assert entry is not None
    assert entry.path == "design/DES-007-portal.md"
    assert entry.body.lstrip().startswith("# ")
    assert library.get("DES-999") is None


def test_search_puts_title_matches_first(library: Library) -> None:
    results = library.search("ポータル")

    assert "DES-007" in [result["id"] for result in results if "ポータル" in result["title"]]
    assert all("snippet" in result for result in results)
    in_title = ["ポータル" in result["title"] for result in results]
    assert in_title == sorted(in_title, reverse=True)


def test_snippet_is_plain_text(library: Library) -> None:
    """抜粋は、画面にそのまま出す。Markdown の記号やリンク先を残さない。"""
    snippets = [result["snippet"] for result in library.search("フォールバック")]

    assert snippets
    for snippet in snippets:
        assert not set(snippet) & set("#|`*[]")
        assert "](" not in snippet and ".md" not in snippet


def test_search_ignores_case_and_blank_text(library: Library) -> None:
    assert library.search("container apps") == library.search("Container Apps") != []
    assert library.search("   ") == []
    assert library.search("どこにも書いていないことば") == []
