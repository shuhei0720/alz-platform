"""文書（docs/）の検証と、自動生成ブロックの更新。

- 各文書の先頭に見出し情報（YAML）を置き、スキーマで検証する。
- 文書 ID・ファイル名・置き場所の対応と、相対リンクの切れを検証する。
- テストの `@pytest.mark.req` が、要件定義書にある要件 ID を指していることを検証する。
- `<!-- generated:名前:start -->` と `<!-- generated:名前:end -->` で囲んだ部分は、
  設定やスキーマから生成する。手で書いた内容が設定とずれるのを防ぐ。
"""

from __future__ import annotations

import ast
import datetime
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from alzkit import config, schema
from alzkit.paths import RepoPaths
from alzkit.problems import Problem

DIRECTORY_BY_PREFIX = {
    "REQ": "requirements",
    "DES": "design",
    "ADR": "adr",
    "OPS": "operations",
    "GUIDE": "guide",
}
AUDIENCE_LABEL = {"platform": "基盤管理者", "user": "利用者"}
STATUS_LABEL = {"draft": "作成中", "approved": "承認済み", "superseded": "廃止"}

FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
FENCED_CODE = re.compile(r"^(```|~~~).*?^\1\s*$", re.DOTALL | re.MULTILINE)
INLINE_CODE = re.compile(r"`[^`\n]*`")
LINK = re.compile(r"\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
EXTERNAL = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
REQUIREMENT_ROW = re.compile(r"^\|\s*((?:FR|NFR)-[A-Z]+-[0-9]{2,})\s*\|", re.MULTILINE)
GENERATED = re.compile(
    r"(<!-- generated:(?P<name>[a-z-]+):start -->\n)"
    r"(?P<body>.*?)"
    r"(<!-- generated:(?P=name):end -->)",
    re.DOTALL,
)


@dataclass(frozen=True)
class Document:
    path: Path
    meta: dict[str, Any]
    body: str

    @property
    def id(self) -> str:
        return str(self.meta.get("id", ""))


def split_front_matter(text: str) -> tuple[dict[str, Any] | None, str]:
    """見出し情報と本文に分ける。見出し情報がなければ `(None, text)`。"""
    match = FRONT_MATTER.match(text)
    if not match:
        return None, text
    meta = yaml.safe_load(match.group(1))
    # YAML は 2026-12-17 を日付型に変換する。スキーマは文字列で検証するので戻す。
    if isinstance(meta, dict):
        meta = {
            key: value.isoformat() if isinstance(value, datetime.date) else value
            for key, value in meta.items()
        }
    return meta, text[match.end() :]


def managed_documents(paths: RepoPaths) -> list[Path]:
    """見出し情報が必要な文書。docs/README.md は一覧なので対象外。"""
    return sorted(path for path in paths.docs.rglob("*.md") if path != paths.docs / "README.md")


def read_documents(paths: RepoPaths) -> tuple[list[Document], list[Problem]]:
    documents: list[Document] = []
    problems: list[Problem] = []
    for path in managed_documents(paths):
        source = paths.relative(path)
        meta, body = split_front_matter(path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            problems.append(
                Problem(source, "", "先頭に見出し情報（--- で囲んだ YAML）がありません")
            )
            continue
        problems += schema.validate(meta, "doc-frontmatter.schema.json", paths.schemas, source)
        documents.append(Document(path=path, meta=meta, body=body))
    return documents, problems


def check_documents(paths: RepoPaths) -> list[Problem]:
    documents, problems = read_documents(paths)
    problems += _check_identity(paths, documents)
    for path in [*managed_documents(paths), paths.docs / "README.md", paths.root / "README.md"]:
        if path.is_file():
            problems += _check_links(paths, path)
    problems += _check_requirements(paths)
    problems += _check_generated(paths)
    return problems


def _check_identity(paths: RepoPaths, documents: list[Document]) -> list[Problem]:
    problems: list[Problem] = []
    seen: dict[str, Path] = {}
    ids = {document.id for document in documents}
    for document in documents:
        source = paths.relative(document.path)
        doc_id = document.id
        prefix = doc_id.split("-", 1)[0]
        if prefix not in DIRECTORY_BY_PREFIX:
            continue  # スキーマ違反として報告済み

        if doc_id in seen:
            problems.append(
                Problem(source, "", f"文書 ID {doc_id} が {paths.relative(seen[doc_id])} と重複")
            )
        seen.setdefault(doc_id, document.path)

        stem = document.path.stem
        if stem != doc_id and not stem.startswith(f"{doc_id}-"):
            problems.append(Problem(source, "", f"ファイル名を {doc_id}-<名前>.md にしてください"))

        expected_dir = paths.docs / DIRECTORY_BY_PREFIX[prefix]
        if document.path.parent != expected_dir:
            problems.append(
                Problem(source, "", f"{doc_id} は {paths.relative(expected_dir)}/ に置いてください")
            )

        try:
            datetime.date.fromisoformat(str(document.meta.get("updated", "")))
        except ValueError:
            problems.append(Problem(source, "/updated", "日付として正しくありません"))

        successor = document.meta.get("superseded_by")
        if document.meta.get("status") == "superseded" and not successor:
            problems.append(
                Problem(source, "/superseded_by", "廃止した文書には後継を書いてください")
            )
        if successor and successor not in ids:
            problems.append(Problem(source, "/superseded_by", f"文書 {successor} がありません"))
    return problems


def _strip_code(text: str) -> str:
    return INLINE_CODE.sub("", FENCED_CODE.sub("", text))


def _check_links(paths: RepoPaths, path: Path) -> list[Problem]:
    problems: list[Problem] = []
    source = paths.relative(path)
    for target in LINK.findall(_strip_code(path.read_text(encoding="utf-8"))):
        if EXTERNAL.match(target) or target.startswith("#"):
            continue
        file_part = target.split("#", 1)[0]
        resolved = (path.parent / file_part).resolve()
        if not resolved.is_relative_to(paths.root.resolve()):
            problems.append(Problem(source, "", f"リポジトリの外を指すリンクです: {target}"))
        elif not resolved.exists():
            problems.append(Problem(source, "", f"リンク先がありません: {target}"))
    return problems


# --- 要件とテストの対応 -----------------------------------------------------


def requirement_ids(paths: RepoPaths) -> tuple[dict[str, str], list[Problem]]:
    """要件 ID と、それを定義している文書。同じ ID の重複は問題として返す。"""
    defined: dict[str, str] = {}
    problems: list[Problem] = []
    for path in sorted((paths.docs / DIRECTORY_BY_PREFIX["REQ"]).glob("*.md")):
        source = paths.relative(path)
        # 対応表（自動生成ブロック）にも要件 ID の行があるので、定義としては数えない。
        text = GENERATED.sub("", path.read_text(encoding="utf-8"))
        for requirement in REQUIREMENT_ROW.findall(text):
            if requirement in defined:
                problems.append(Problem(source, "", f"要件 ID {requirement} が重複しています"))
            defined.setdefault(requirement, source)
    return defined, problems


def _requirement_marker(node: ast.AST) -> ast.Call | None:
    """`pytest.mark.req(...)` の呼び出しならそれを返す。"""
    if not isinstance(node, ast.Call):
        return None
    function = node.func
    if (
        isinstance(function, ast.Attribute)
        and function.attr == "req"
        and isinstance(function.value, ast.Attribute)
        and function.value.attr == "mark"
    ):
        return node
    return None


def requirement_references(paths: RepoPaths) -> tuple[dict[str, list[str]], list[Problem]]:
    """テストの `@pytest.mark.req` から、要件 ID ごとのテストの一覧を作る。"""
    references: dict[str, list[str]] = {}
    problems: list[Problem] = []
    for path in sorted(paths.tests.rglob("*.py")):
        source = paths.relative(path)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=source)

        # デコレーターとして付いているものはテスト名で、それ以外はファイル名で記録する。
        labels: dict[int, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                for decorator in node.decorator_list:
                    labels[id(decorator)] = f"{source}::{node.name}"

        for node in ast.walk(tree):
            marker = _requirement_marker(node)
            if marker is None:
                continue
            for argument in marker.args:
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    references.setdefault(argument.value, []).append(labels.get(id(node), source))
                else:
                    problems.append(
                        Problem(
                            source,
                            f"{marker.lineno} 行目",
                            "pytest.mark.req には要件 ID を文字列で直接書いてください",
                        )
                    )
    return references, problems


def _check_requirements(paths: RepoPaths) -> list[Problem]:
    defined, problems = requirement_ids(paths)
    references, reference_problems = requirement_references(paths)
    problems += reference_problems
    for requirement in sorted(set(references) - set(defined)):
        for test in references[requirement]:
            problems.append(
                Problem(test.split("::", 1)[0], "", f"要件 {requirement} は要件定義書にありません")
            )
    return problems


# --- 自動生成ブロック -------------------------------------------------------


def _cell(value: Any) -> str:
    if isinstance(value, bool):
        return "有効" if value else "無効"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _table(header: list[str], rows: list[list[Any]]) -> str:
    lines = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join(":--" for _ in header) + "|",
        *("| " + " | ".join(_cell(value) for value in row) + " |" for row in rows),
    ]
    return "\n".join(lines) + "\n"


def render_index(paths: RepoPaths, target: Path) -> str:
    """文書一覧。`target`（一覧を載せるファイル）からの相対リンクにする。"""
    documents, _ = read_documents(paths)
    rows = []
    for document in sorted(documents, key=lambda d: (d.id.split("-")[0], d.id)):
        link = Path(
            *document.path.resolve().relative_to(target.parent.resolve(), walk_up=True).parts
        ).as_posix()
        rows.append(
            [
                document.id,
                f"[{document.meta.get('title', '')}]({link})",
                AUDIENCE_LABEL.get(document.meta.get("audience"), ""),
                STATUS_LABEL.get(document.meta.get("status"), ""),
                document.meta.get("updated", ""),
            ]
        )
    return _table(["ID", "題名", "読者", "状態", "更新日"], rows)


def render_toggles(paths: RepoPaths, target: Path) -> str:
    """切り替え項目の一覧。スキーマとプロファイルから作る。"""
    del target
    schemas = schema.load_schemas(paths.schemas)
    items = schemas[config.TOGGLES_SCHEMA]["$defs"]["items"]
    keys = config.read_toggle_keys(paths.schemas)
    profiles = {
        path.stem: config.read_yaml(path)["toggles"]
        for path in sorted((paths.config / "profiles").glob("*.yaml"))
    }
    rows = [
        [
            items[key]["title"],
            f"`{key}`",
            *(profile[key] for profile in profiles.values()),
            "できる" if key in keys.regional else "できない",
            items[key]["description"],
        ]
        for key in keys.all
    ]
    return _table(["項目", "キー", *profiles, "リージョン単位の上書き", "説明"], rows)


def render_traceability(paths: RepoPaths, target: Path) -> str:
    """要件とテストの対応表。テストのある要件だけを並べ、全体に対する数を添える。"""
    del target
    defined, _ = requirement_ids(paths)
    references, _ = requirement_references(paths)
    covered = sorted(requirement for requirement in references if requirement in defined)
    rows = [
        [requirement, ", ".join(f"`{test}`" for test in sorted(set(references[requirement])))]
        for requirement in covered
    ]
    summary = f"テストが対応している要件: {len(covered)} / {len(defined)}\n\n"
    return summary + _table(["要件", "テスト"], rows)


GENERATORS: dict[str, Callable[[RepoPaths, Path], str]] = {
    "index": render_index,
    "toggles": render_toggles,
    "traceability": render_traceability,
}


def _files_with_generated_blocks(paths: RepoPaths) -> list[Path]:
    candidates = [paths.root / "README.md", *sorted(paths.docs.rglob("*.md"))]
    return [path for path in candidates if path.is_file()]


def regenerate(paths: RepoPaths, path: Path) -> tuple[str, list[Problem]]:
    """`path` の自動生成ブロックを作り直した全文を返す。"""
    problems: list[Problem] = []
    source = paths.relative(path)

    def replace(match: re.Match[str]) -> str:
        name = match.group("name")
        if name not in GENERATORS:
            problems.append(Problem(source, "", f"自動生成ブロック '{name}' は定義されていません"))
            return match.group(0)
        return match.group(1) + GENERATORS[name](paths, path) + match.group(4)

    return GENERATED.sub(replace, path.read_text(encoding="utf-8")), problems


def _check_generated(paths: RepoPaths) -> list[Problem]:
    problems: list[Problem] = []
    for path in _files_with_generated_blocks(paths):
        expected, block_problems = regenerate(paths, path)
        problems += block_problems
        if expected != path.read_text(encoding="utf-8"):
            problems.append(
                Problem(
                    paths.relative(path),
                    "",
                    "自動生成ブロックが古くなっています。`uv run alzkit docs generate` で更新",
                )
            )
    return problems


def write_generated(paths: RepoPaths) -> tuple[list[Path], list[Problem]]:
    """自動生成ブロックを書き直す。変更したファイルを返す。"""
    changed: list[Path] = []
    problems: list[Problem] = []
    for path in _files_with_generated_blocks(paths):
        expected, block_problems = regenerate(paths, path)
        problems += block_problems
        if expected != path.read_text(encoding="utf-8"):
            path.write_text(expected, encoding="utf-8")
            changed.append(path)
    return changed, problems
