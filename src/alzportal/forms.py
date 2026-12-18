"""申請のフォームと、払い出しの定義（config/landing-zones/<名前>.yaml）の読み書き。

- フォームは、CI が検証に使うスキーマ（schemas/landing-zone.schema.json）から作る（FR-PRT-03）
- 申請の値を、いまの定義に重ねて、CI と同じ検証をする（alzkit.validate）
- 何が変わるかを、人が読める形にする
"""

from __future__ import annotations

import copy
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from alzkit import config, schema, validate
from alzkit.config import Platform
from alzkit.paths import RepoPaths

SCHEMA = "landing-zone.schema.json"
_FOLDER = "config/landing-zones/"
_HEADER = "# 払い出しの定義。ポータルの申請で書いた。書き方: docs/design/DES-006-vending.md\n"


@dataclass(frozen=True)
class Kind:
    key: str
    title: str
    summary: str
    fields: tuple[str, ...]
    """払い出しの定義のうち、この申請で変えられる項目。"""
    new: bool = False
    """新しい払い出しを作る申請か。"""


KINDS = [
    Kind(
        "subscription",
        "サブスクリプションの払い出し",
        "新しいシステムのために、サブスクリプションを用意する。",
        (
            "display_name",
            "owner",
            "management_group",
            "subscription_id",
            "workload",
            "budget",
            "access",
            "networks",
        ),
        new=True,
    ),
    Kind("network", "VNet の払い出しと拡張", "VNet を払い出す。サブネットを足す。", ("networks",)),
    Kind("access", "権限の付与", "使う人を足す、外す、ロールを変える。", ("access",)),
    Kind("budget", "予算の変更", "月の予算を変える。", ("budget",)),
    Kind(
        "exemption",
        "ポリシーの適用除外",
        "基盤のポリシーのうち、掛けないものを、期限付きで申請する。",
        ("exemptions",),
    ),
    Kind(
        "defender",
        "Defender for Cloud のプランの変更",
        "有料のプランを、足す、外す。",
        ("defender_plans",),
    ),
    Kind(
        "retire",
        "サブスクリプションの廃止",
        "使い終えたサブスクリプションを、廃止用の場所へ移す。リソースは消えない。",
        ("decommissioned",),
    ),
]


class Invalid(Exception):
    """申請の内容に、直すところがある。"""

    def __init__(self, problems: list[dict[str, str]]) -> None:
        super().__init__("申請の内容に問題があります")
        self.problems = problems
        """`location` は、フォームの中の位置（`/networks/japaneast/size` の形）。"""


@dataclass(frozen=True)
class Change:
    label: str
    """何が変わるか（「ネットワーク › japaneast › サブネット」の形）。"""
    before: str
    after: str


class Forms:
    def __init__(self, repo: RepoPaths, platform: Platform) -> None:
        self._repo = repo
        self._platform = platform
        self._schema = _resolved(schema.load_schemas(repo.schemas))

    def schema(self, kind: Kind) -> dict[str, Any]:
        """この種類の申請のフォーム。払い出しのスキーマから、変えられる項目だけを取り出す。"""
        properties = {name: copy.deepcopy(self._schema["properties"][name]) for name in kind.fields}
        required = [name for name in self._schema["required"] if name in kind.fields]
        if "networks" in properties:
            # リージョンは、基盤にあるものだけ。項目として並べる。
            network = properties["networks"].pop("additionalProperties")
            properties["networks"]["properties"] = {
                region: {**copy.deepcopy(network), "title": region}
                for region in self._platform.regions
            }
            properties["networks"]["additionalProperties"] = False
        if kind.new:
            name = {
                "title": "名前",
                "description": "払い出しの名前。英小文字で始まる 3〜30 文字（英小文字、数字、"
                "ハイフン）。リソースの名前に使うので、後から変えられない。",
                "type": "string",
                "pattern": config.LANDING_ZONE_NAME,
            }
            properties = {"name": name, **properties}
            required = ["name", *required]
            if self._platform.billing_scope is None:
                # 課金の設定がない基盤では、サブスクリプションを新しく作れない。
                properties["subscription_id"]["description"] = (
                    "使うサブスクリプションの ID。この基盤では、サブスクリプションを"
                    "新しく作れないので、先に用意したものを書く。"
                )
                required.append("subscription_id")
        return {
            "type": "object",
            "additionalProperties": False,
            "required": required,
            "properties": properties,
        }

    def accepted(self, kind: Kind, value: Any) -> dict[str, Any]:
        """フォームから届いた値を、確かめて返す。直すところがあれば Invalid。"""
        form = self.schema(kind)
        value = _pruned(value) if isinstance(value, dict) else {}
        # 空の一覧は、「なし」に意味がある項目（有料のプラン）でだけ残す。
        # ほかは、書かなかったことにする。
        value = {
            name: item
            for name, item in value.items()
            if item != [] or not form["properties"].get(name, {}).get("minItems")
        }
        problems = _form_problems(form, value)
        if problems:
            raise Invalid(problems)
        return value

    def merged(self, kind: Kind, current: dict[str, Any], value: dict[str, Any]) -> dict[str, Any]:
        """いまの定義の、この申請で変えられる項目だけを、申請の値に置き換える。"""
        definition = {name: item for name, item in current.items() if name not in kind.fields}
        definition.update({name: value[name] for name in kind.fields if name in value})
        order = list(self._schema["properties"])
        return dict(sorted(definition.items(), key=lambda item: order.index(item[0])))

    def problems(self, name: str, definition: dict[str, Any]) -> list[dict[str, str]]:
        """CI と同じ検証。配布物に入っている設定に、この定義を置いて、確かめる。"""
        source = path(name)
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            shutil.copytree(self._repo.config, root / "config")
            shutil.copytree(self._repo.schemas, root / "schemas")
            (root / source).write_text(self.render(definition), encoding="utf-8")
            found = validate.validate_config(RepoPaths(root))
        # 配布物の払い出しの定義は、CI を通っている。ここで見つかる問題は、この定義が起こしたもの。
        # ほかの払い出しで見つかった問題（サブスクリプションの重なりなど）には、
        # ファイルの名前を付ける。
        return [
            {"location": problem.location, "message": problem.message}
            if problem.source == source
            else {"location": "", "message": f"{problem.source}: {problem.message}"}
            for problem in found
            if problem.level == "error" and problem.source.startswith(_FOLDER)
        ]

    def render(self, definition: Mapping[str, Any]) -> str:
        """定義を、ファイルの中身にする。"""
        return _HEADER + yaml.safe_dump(
            dict(definition), allow_unicode=True, sort_keys=False, width=1000
        )

    def changes(
        self, kind: Kind, before: Mapping[str, Any] | None, after: Mapping[str, Any]
    ) -> list[Change]:
        """この申請で、何が変わるか。"""
        return _changes(
            {name: self._schema["properties"][name] for name in kind.fields},
            {name: (before or {}).get(name) for name in kind.fields},
            {name: after.get(name) for name in kind.fields},
        )


def path(name: str) -> str:
    """払い出しの定義の、リポジトリの中での場所。"""
    return f"{_FOLDER}{name}.yaml"


# フォームの検査で見つけた問題の、画面に出す文。画面も同じことを先に確かめるので、ふつうは出ない。
_MESSAGES = {
    "pattern": "形が合っていません",
    "type": "形が合っていません",
    "enum": "選べない値です",
    "minimum": "小さすぎます",
    "maximum": "大きすぎます",
    "minLength": "短すぎます",
    "maxLength": "長すぎます",
    "minItems": "1 つ以上、入れてください",
    "uniqueItems": "同じものが重なっています",
    "additionalProperties": "ここに書けない項目があります",
}


def _form_problems(form: Mapping[str, Any], value: Any) -> list[dict[str, str]]:
    problems = []
    for error in Draft202012Validator(form).iter_errors(value):
        location = "".join(f"/{part}" for part in error.absolute_path)
        if error.validator in ("required", "dependentRequired"):
            # 抜けている項目ごとに、その項目の位置で知らせる。
            wanted = error.validator_value
            if isinstance(wanted, dict):
                wanted = [
                    name for key, names in wanted.items() if key in error.instance for name in names
                ]
            problems += [
                {"location": f"{location}/{name}", "message": "入力が要ります"}
                for name in wanted
                if name not in error.instance
            ]
        else:
            message = _MESSAGES.get(str(error.validator), error.message)
            problems.append({"location": location, "message": message})
    return problems


def _resolved(schemas: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """払い出しのスキーマの、ほかの場所への参照（$ref）を、中身に置き換える。画面は、参照をたどらない。"""

    def resolve(node: Any, home: str) -> Any:
        if isinstance(node, list):
            return [resolve(item, home) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            file, _, pointer = node["$ref"].partition("#")
            target: Any = schemas[file or home]
            for part in pointer.strip("/").split("/"):
                target = target[part]
            rest = {key: value for key, value in node.items() if key != "$ref"}
            return {**resolve(target, file or home), **resolve(rest, home)}
        return {key: resolve(value, home) for key, value in node.items() if key != "$defs"}

    found: dict[str, Any] = resolve(schemas[SCHEMA], SCHEMA)
    return found


def _pruned(value: Any) -> Any:
    """空のまま送られた欄（空文字、空の一覧、空のまとまり）を、書かなかったことにする。

    いちばん上の項目の、空の一覧は残す（残すかどうかは、項目ごとに、呼び出した側が決める）。
    """

    def prune(node: Any) -> Any:
        if isinstance(node, dict):
            items = {key: prune(item) for key, item in node.items()}
            return {key: item for key, item in items.items() if item not in (None, "", [], {})}
        if isinstance(node, list):
            return [prune(item) for item in node]
        return node

    # 「しない」（false）は、書かないのと同じ。
    return {
        key: item
        for key, item in ((key, prune(item)) for key, item in value.items())
        if item not in (None, "", {}) and item is not False
    }


def _changes(schemas: Mapping[str, Any], before: Any, after: Any, label: str = "") -> list[Change]:
    """変わるところを、人が読める形にする。`schemas` は、項目ごとのスキーマ。"""
    found: list[Change] = []
    for name in schemas:
        node = schemas[name]
        title = f"{label} › {node.get('title', name)}" if label else node.get("title", name)
        old, new = (before or {}).get(name), (after or {}).get(name)
        if old == new:
            continue
        nested = node.get("properties")
        each = node.get("additionalProperties")
        if nested:
            found += _changes(nested, old, new, title)
        elif isinstance(each, dict):
            # 名前からまとまりへの対応（リージョンごとのネットワーク）。名前ごとに比べる。
            names = dict.fromkeys([*(old or {}), *(new or {})])
            found += _changes({key: {**each, "title": key} for key in names}, old, new, title)
        elif isinstance(old, list) or isinstance(new, list):
            removed = [item for item in old or [] if item not in (new or [])]
            added = [item for item in new or [] if item not in (old or [])]
            found += [Change(title, _text(item, node), "") for item in removed]
            found += [Change(title, "", _text(item, node)) for item in added]
            if not removed and not added:
                # 「書かない（既定に従う）」と「空（なし）」の違い。
                found.append(Change(title, _text(old, node), _text(new, node)))
        else:
            found.append(Change(title, _text(old, node), _text(new, node)))
    return found


def _text(value: Any, node: Mapping[str, Any]) -> str:
    """値を、1 行の文にする。まとまりは、「名前: 値」を並べる。"""
    if value is None:
        return ""
    if isinstance(value, dict):
        properties = node.get("items", node).get("properties", {})
        return "、".join(
            f"{properties.get(key, {}).get('title', key)}: {_text(item, properties.get(key, {}))}"
            for key, item in value.items()
        )
    if isinstance(value, list):
        return "、".join(_text(item, node.get("items", {})) for item in value) or "なし"
    if isinstance(value, bool):
        return "する" if value else "しない"
    return str(value)
