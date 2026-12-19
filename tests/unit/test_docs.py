from __future__ import annotations

from pathlib import Path

import pytest

from alzkit import docs
from alzkit.paths import RepoPaths

VALID = """---
id: {doc_id}
title: {title}
status: draft
updated: 2026-12-17
---

# {title}
"""


def _write(paths: RepoPaths, relative: str, text: str) -> Path:
    path = paths.docs / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _doc(paths: RepoPaths, relative: str, doc_id: str, body: str = "", title: str = "題名") -> Path:
    return _write(paths, relative, VALID.format(doc_id=doc_id, title=title) + body)


def _messages(paths: RepoPaths) -> list[str]:
    return [str(problem) for problem in docs.check_documents(paths)]


def test_front_matter_is_split_and_dates_stay_strings() -> None:
    meta, body = docs.split_front_matter(VALID.format(doc_id="REQ-001", title="要件"))

    assert meta == {
        "id": "REQ-001",
        "title": "要件",
        "status": "draft",
        "updated": "2026-12-17",
    }
    assert body.strip() == "# 要件"
    assert docs.split_front_matter("# 見出し情報なし\n") == (None, "# 見出し情報なし\n")


def test_valid_documents_pass(scratch_repo: RepoPaths) -> None:
    _doc(
        scratch_repo,
        "requirements/REQ-001-requirements.md",
        "REQ-001",
        "[設計](../design/DES-001.md)\n",
    )
    _doc(scratch_repo, "design/DES-001.md", "DES-001")

    assert _messages(scratch_repo) == []


def test_missing_front_matter(scratch_repo: RepoPaths) -> None:
    _write(scratch_repo, "design/DES-001-x.md", "# 見出し情報なし\n")
    assert any("見出し情報" in message for message in _messages(scratch_repo))


def test_front_matter_is_validated_by_schema(scratch_repo: RepoPaths) -> None:
    _write(
        scratch_repo,
        "design/DES-001-x.md",
        VALID.format(doc_id="DES-001", title="題名").replace("status: draft", "status: done"),
    )
    problems = docs.check_documents(scratch_repo)
    assert [problem.location for problem in problems] == ["/status"]


def test_id_filename_and_directory_must_agree(scratch_repo: RepoPaths) -> None:
    _doc(scratch_repo, "design/architecture.md", "DES-001")
    _doc(scratch_repo, "design/ADR-0001-x.md", "ADR-0001")

    messages = _messages(scratch_repo)

    assert any("ファイル名を DES-001-<名前>.md" in message for message in messages)
    assert any("ADR-0001 は docs/adr/ に置いて" in message for message in messages)


def test_duplicate_ids(scratch_repo: RepoPaths) -> None:
    _doc(scratch_repo, "design/DES-001-a.md", "DES-001")
    _doc(scratch_repo, "design/DES-001-b.md", "DES-001")
    assert any("重複" in message for message in _messages(scratch_repo))


def test_invalid_date(scratch_repo: RepoPaths) -> None:
    _write(
        scratch_repo,
        "design/DES-001-x.md",
        VALID.format(doc_id="DES-001", title="題名").replace("2026-12-17", "'2026-13-40'"),
    )
    assert any("日付として正しくありません" in message for message in _messages(scratch_repo))


def test_superseded_document_needs_existing_successor(scratch_repo: RepoPaths) -> None:
    text = VALID.format(doc_id="ADR-0001", title="旧").replace(
        "status: draft", "status: superseded"
    )
    _write(scratch_repo, "adr/ADR-0001-old.md", text)
    assert any("後継を書いて" in message for message in _messages(scratch_repo))

    _write(
        scratch_repo,
        "adr/ADR-0001-old.md",
        text.replace("updated:", "superseded_by: ADR-0002\nupdated:"),
    )
    assert any("文書 ADR-0002 がありません" in message for message in _messages(scratch_repo))

    _doc(scratch_repo, "adr/ADR-0002-new.md", "ADR-0002")
    assert _messages(scratch_repo) == []


def test_broken_and_escaping_links_are_reported(scratch_repo: RepoPaths) -> None:
    body = "[ない](missing.md) [外](../../../etc/passwd) [外部](https://example.com) [節](#x)\n"
    _doc(scratch_repo, "design/DES-001-x.md", "DES-001", body)

    messages = _messages(scratch_repo)

    assert len(messages) == 2
    assert any("リンク先がありません: missing.md" in message for message in messages)
    assert any("リポジトリの外を指す" in message for message in messages)


def test_links_inside_code_are_ignored(scratch_repo: RepoPaths) -> None:
    body = "`[x](missing.md)`\n\n```\n[y](missing-too.md)\n```\n"
    _doc(scratch_repo, "design/DES-001-x.md", "DES-001", body)
    assert _messages(scratch_repo) == []


def test_link_with_anchor_checks_the_file_part(scratch_repo: RepoPaths) -> None:
    _doc(scratch_repo, "design/DES-001-x.md", "DES-001", "[節](DES-002-y.md#section)\n")
    _doc(scratch_repo, "design/DES-002-y.md", "DES-002")
    assert _messages(scratch_repo) == []


def test_generated_index_is_checked_and_rewritten(scratch_repo: RepoPaths) -> None:
    _doc(scratch_repo, "requirements/REQ-001-requirements.md", "REQ-001", title="要件定義書")
    _doc(scratch_repo, "adr/ADR-0001-x.md", "ADR-0001", title="判断")
    readme = _write(
        scratch_repo,
        "README.md",
        "# 文書\n\n<!-- generated:index:start -->\n古い\n<!-- generated:index:end -->\n",
    )

    assert any("自動生成ブロックが古く" in message for message in _messages(scratch_repo))

    changed, problems = docs.write_generated(scratch_repo)

    assert changed == [readme] and problems == []
    text = readme.read_text(encoding="utf-8")
    assert "| ADR-0001 | [判断](adr/ADR-0001-x.md) | 作成中 | 2026-12-17 |" in text
    assert text.index("ADR-0001") < text.index("REQ-001")
    assert "古い" not in text
    assert _messages(scratch_repo) == []
    assert docs.write_generated(scratch_repo) == ([], [])


@pytest.mark.req("FR-DOC-03")
def test_generated_toggles_table_follows_schema_and_profiles(scratch_repo: RepoPaths) -> None:
    table = docs.render_toggles(scratch_repo, scratch_repo.docs / "x.md")

    lines = table.splitlines()
    assert lines[0] == "| 項目 | キー | free | production | 説明 | 費用がかかるもの | 部品 |"
    assert any(line.startswith("| Azure Firewall | `firewall` | 無効 | 有効 |") for line in lines)
    # 費用のかかる項目には何にかかるかを、かからない項目には「なし」を書く。
    cells = {line.split(" | ")[1]: line.rstrip(" |").split(" | ")[-2:] for line in lines[2:]}
    assert cells["`guardrails_enforced`"] == ["なし", "済み"]
    assert cells["`firewall`"][0] not in ("", "なし")
    # まだ作っていない部品は、そう書く（選べない）。
    assert cells["`firewall`"][1] == "済み"
    assert cells["`sentinel`"][1] == "済み"
    assert cells["`log_immutable_export`"][1] == "済み"
    assert cells["`network_security_perimeter`"][1] == "まだ（選べない）"
    assert any(
        line.startswith("| DDoS 保護 | `ddos_protection` | none | network |")
        for line in table.splitlines()
    )
    # 一覧で書く項目は、並べて出す。
    assert any(
        line.startswith(
            "| Defender for Cloud の有料プラン | `defender_plans` | resource_manager、key_vault | "
        )
        for line in table.splitlines()
    )


def test_unknown_generated_block(scratch_repo: RepoPaths) -> None:
    _write(
        scratch_repo, "README.md", "<!-- generated:nope:start -->\n<!-- generated:nope:end -->\n"
    )
    assert any("'nope' は定義されていません" in message for message in _messages(scratch_repo))


REQUIREMENTS = """
| ID | 要件 |
|:--|:--|
| FR-NET-01 | ハブを置く |
| NFR-OPS-03 | 削除を止める |
"""


def _test_file(paths: RepoPaths, relative: str, text: str) -> None:
    path = paths.tests / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_requirement_markers_must_point_to_defined_requirements(scratch_repo: RepoPaths) -> None:
    _doc(scratch_repo, "requirements/REQ-001-requirements.md", "REQ-001", REQUIREMENTS)
    _test_file(
        scratch_repo,
        "spec/test_network.py",
        "import pytest\n\n\n"
        '@pytest.mark.req("FR-NET-01", "FR-NET-99")\n'
        "def test_hub():\n    pass\n",
    )

    assert _messages(scratch_repo) == [
        "[error] tests/spec/test_network.py: 要件 FR-NET-99 は要件定義書にありません"
    ]


def test_requirement_marker_arguments_must_be_literal_strings(scratch_repo: RepoPaths) -> None:
    _doc(scratch_repo, "requirements/REQ-001-requirements.md", "REQ-001", REQUIREMENTS)
    _test_file(
        scratch_repo,
        "spec/test_network.py",
        'import pytest\n\nID = "FR-NET-01"\n\n\n@pytest.mark.req(ID)\ndef test_hub():\n    pass\n',
    )

    assert _messages(scratch_repo) == [
        "[error] tests/spec/test_network.py:6 行目: "
        "pytest.mark.req には要件 ID を文字列で直接書いてください"
    ]


def test_duplicate_requirement_ids_are_reported(scratch_repo: RepoPaths) -> None:
    _doc(
        scratch_repo,
        "requirements/REQ-001-requirements.md",
        "REQ-001",
        REQUIREMENTS + "| FR-NET-01 | 重複 |\n",
    )

    assert _messages(scratch_repo) == [
        "[error] docs/requirements/REQ-001-requirements.md: 要件 ID FR-NET-01 が重複しています"
    ]


def test_traceability_table_lists_tests_per_requirement(scratch_repo: RepoPaths) -> None:
    block = "<!-- generated:traceability:start -->\n<!-- generated:traceability:end -->\n"
    path = _doc(
        scratch_repo, "requirements/REQ-001-requirements.md", "REQ-001", REQUIREMENTS + block
    )
    _test_file(
        scratch_repo,
        "plan/test_guard.py",
        "import pytest\n\n"
        'pytestmark = pytest.mark.req("NFR-OPS-03")\n\n\n'
        '@pytest.mark.req("NFR-OPS-03")\ndef test_guard():\n    pass\n',
    )

    assert any("古くなっています" in message for message in _messages(scratch_repo))
    docs.write_generated(scratch_repo)

    text = path.read_text(encoding="utf-8")
    assert "テストが対応している要件: 1 / 2" in text
    assert (
        "| NFR-OPS-03 | `tests/plan/test_guard.py`, `tests/plan/test_guard.py::test_guard` |"
        in text
    )
    assert "FR-NET-01 |  " not in text
    assert _messages(scratch_repo) == []


@pytest.mark.req("FR-DOC-02")
def test_repository_documents_pass(repo: RepoPaths) -> None:
    assert [str(problem) for problem in docs.check_documents(repo)] == []


@pytest.mark.parametrize("prefix", sorted(docs.DIRECTORY_BY_PREFIX))
def test_every_id_prefix_in_schema_has_a_directory(repo: RepoPaths, prefix: str) -> None:
    from alzkit import schema

    pattern = schema.load_schemas(repo.schemas)["doc-frontmatter.schema.json"]["properties"]["id"][
        "pattern"
    ]
    assert prefix in pattern
