"""申請のフォームと、設定ファイルの読み書き。

申請の多くは、設定ファイルのうち、種類ごとに決まった項目だけを変える。変えるファイルは 3 種類。
払い出しの定義（config/landing-zones/<名前>.yaml）、チームの定義（config/teams/<名前>.yaml）、
基盤の設定（config/settings.yaml）。種まきで決める設定（config/platform.yaml）は、申請では変えない。
CI も、ポータルが出した PR が、これらのほかを変えていたら、通さない。
アカウントの作成は、ファイルを変えない（名前を、リポジトリに出さない）。フォームは、ここで決める。

- フォームは、CI が検証に使うスキーマ（schemas/*.schema.json）から作る（FR-PRT-03、FR-PRT-27）
- 申請の値を、いまの内容に重ねて、CI と同じ検証をする（alzkit.validate）
- 何が変わるかを、人が読める形にする
"""

from __future__ import annotations

import copy
import re
import shutil
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from alzkit import config, schema, validate
from alzkit.config import Platform
from alzkit.paths import RepoPaths

SCHEMA = "landing-zone.schema.json"
PLATFORM_SCHEMA = "settings.schema.json"
TEAM_SCHEMA = "team.schema.json"
ACCOUNT = "account"
ACCOUNT_NAME = r"^(?!.*\.\.)[a-z0-9](?:[a-z0-9._-]{0,38}[a-z0-9])?$"
"""アカウントのサインインの名前の、@ の前。"""
PLATFORM_FILE = f"config/{config.SETTINGS_FILE}"
_FOLDER = "config/landing-zones/"
_TEAM_FOLDER = f"config/{config.TEAMS_DIR}/"
_HEADER = "# 払い出しの定義。ポータルの申請で書いた。書き方: docs/design/DES-006-vending.md\n"
_TEAM_HEADER = "# チームの定義。ポータルの申請で書いた。書き方: docs/design/DES-008-teams.md\n"
_PLATFORM_HEADER = (
    "# 基盤全体の入力のうち、運用で変えるもの。ポータルの申請（「基盤の設定」、\n"
    "# 「基盤の構成」、「アドレスの予約と解放」）が、このファイルを書き換える。\n"
    "# コメントは残らない。\n"
    "# 項目の意味と制約は schemas/settings.schema.json にある。\n"
    "# 手で変えるときは、PR にする。検証: uv run alzkit validate --strict\n"
    "#\n"
    "# リポジトリを公開しているなら、ここに書いたメールアドレスは誰でも読める。\n\n"
)


@dataclass(frozen=True)
class Kind:
    key: str
    title: str
    summary: str
    fields: tuple[str, ...]
    """定義のうち、この申請で変えられる項目。アカウントの申請では、フォームの項目。"""
    new: bool = False
    """新しい払い出しを作る申請か。"""
    platform: bool = False
    """払い出しの定義ではなく、基盤の設定（config/settings.yaml）を変える申請か。"""
    team: bool = False
    """払い出しの定義ではなく、チームの定義（config/teams/<名前>.yaml）を変える申請か。"""
    admin: bool = False
    """基盤管理者だけが出せる申請か。"""
    append: bool = False
    """一覧に足すだけの申請か。いまある項目は、フォームに出さず、変えることも消すこともできない。"""
    account: bool = False
    """チームに入る人のアカウントを作る申請か。PR にせず、承認のあと、ポータルが作る。"""

    @property
    def schema(self) -> str:
        return PLATFORM_SCHEMA if self.platform else TEAM_SCHEMA if self.team else SCHEMA

    @property
    def target(self) -> str:
        """申請の対象の種類。`landing_zone`（払い出し）、`team`（チーム）、`platform`（基盤）。"""
        return "platform" if self.platform else "team" if self.team else "landing_zone"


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
        "details",
        "表示名と責任者の変更",
        "ポータルでの表示名と、責任者（予算、Defender for Cloud、サービス正常性の通知の宛先）"
        "を変える。",
        ("display_name", "owner"),
    ),
    Kind(
        "exemption",
        "ポリシーの適用除外",
        "基盤のポリシーのうち、掛けないものを申請する。期限は付けても付けなくてもよい。",
        ("exemptions",),
    ),
    Kind(
        "defender",
        "Defender for Cloud のプランの変更",
        "有料のプランを、足す、外す。",
        ("defender_plans",),
    ),
    Kind(
        "purchase",
        "予約の購入",
        "仮想マシン、データベース、Fabric、AI モデルのスループットなどの予約を買う。"
        "承認されると、そのまま買う。買ったものは取り消せない。",
        ("purchases",),
        append=True,
    ),
    Kind(
        "dns",
        "Private DNS ゾーンの作成",
        "社内だけで使う名前（例: shop.internal）の Private DNS ゾーンを作る。ゾーンは基盤が持ち、"
        "すべてのハブと、この払い出しの VNet にリンクする。作られたあとは、レコードを自由に"
        "登録できる。ゾーンを消すときは、基盤管理者に相談する。",
        ("private_dns_zones",),
        append=True,
    ),
    Kind(
        "firewall",
        "ファイアウォールの穴あけ",
        "この払い出しの VNet から外への通信（または、外から VNet への通信）を、Azure Firewall で"
        "通す。書いたものだけを通し、ほかは通さない。どのスポークにも効く共通ルールは、台帳で"
        "確かめられる。corp の払い出しで、ファイアウォールのある構成（production）で効く。",
        ("firewall_rules",),
    ),
    Kind(
        "retire",
        "サブスクリプションの廃止",
        "使い終えたサブスクリプションを、廃止用の場所へ移す。リソースは消えない。",
        ("decommissioned",),
    ),
    Kind(
        "team",
        "チームの作成",
        "チーム（Entra ID のセキュリティグループ）を作る。払い出しの権限をチームに付けると、"
        "メンバー全員に効く。メンバーは、チームの管理者が、申請なしで足し引きする。",
        ("display_name", "description", "admins", "applications"),
        new=True,
        team=True,
    ),
    Kind(
        "team_change",
        "チームの変更",
        "チームの表示名、説明、チームの管理者を変える。",
        ("display_name", "description", "admins"),
        team=True,
    ),
    Kind(
        "application",
        "アプリの登録",
        "チームのアプリの登録（Entra ID）を足す、変える。シークレットは作らず、"
        "GitHub Actions かマネージド ID で、アプリとして動く。",
        ("applications",),
        team=True,
    ),
    Kind(
        ACCOUNT,
        "アカウントの作成",
        "チームに入る人の、テナントのアカウントを作る。承認されると、申請した人が、はじめの"
        "パスワードを 1 回だけ受け取り、本人に渡す。",
        ("display_name", "name"),
        team=True,
        account=True,
    ),
    Kind(
        "reservation",
        "アドレスの予約と解放",
        "Azure の外（事業所など）で使っている範囲を、VNet に割り当てないように予約する。"
        "予約を外す。",
        ("reservations",),
        platform=True,
    ),
    # 種まきで決める項目（config/platform.yaml。テナント、基盤のサブスクリプション、リポジトリ、
    # 請求先など）は、申請では変えない。
    Kind(
        "settings",
        "基盤の設定",
        "リージョンとアドレス空間、カスタムの Private DNS ゾーンの名前の末尾、予算、通知先、"
        "定期通知、エージェントの利用の上限、予約の購入の上限、払い出しで使える AI のモデル、"
        "共通タグを変える。リポジトリを公開しているなら、ここに書いた内容は、だれでも読める。",
        (
            "regions",
            "custom_dns_suffixes",
            "budgets",
            "contacts",
            "notifications",
            "agents",
            "purchases",
            "ai_models",
            "tags",
        ),
        platform=True,
        admin=True,
    ),
    Kind(
        "benchmark",
        "基盤全体の適用除外",
        "Defender for Cloud の推奨事項（MCSB のポリシー）を、基盤のすべてのサブスクリプションで"
        "除外する。払い出しごとに除外するときは、「ポリシーの適用除外」を使う。",
        ("benchmark_exemptions",),
        platform=True,
        admin=True,
    ),
    Kind(
        "firewall_common",
        "ファイアウォールの共通ルール",
        "すべてのスポークから通す通信（共通ルール）と、DNS Private Resolver の転送ルールを、"
        "足す、変える、消す。払い出しごとのルールは、その払い出しの申請で変える。",
        ("firewall_rules", "dns_forwarding_rules"),
        platform=True,
        admin=True,
    ),
    Kind(
        "toggles",
        "基盤の構成",
        "プロファイル（free、production）を選ぶ。部品を置くか、どの SKU にするか、どの機能を"
        "使うかを、項目ごとに変える。費用のかかる項目には、何に費用がかかるかが出る。",
        ("profile", "toggles"),
        platform=True,
        admin=True,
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


Teams = Callable[[], Mapping[str, Mapping[str, Any]]]
"""チームの定義（config/teams/）を返す関数。キーはチームの名前。"""


class Forms:
    def __init__(self, repo: RepoPaths, platform: Platform, teams: Teams | None = None) -> None:
        self._repo = repo
        self._platform = platform
        # チームは、`main` にあるもの。本物では、配布物の設定と同じ（設定が変わると、配り直す）。
        self._teams: Teams = teams or (lambda: config.read_teams(repo.config))
        schemas = schema.load_schemas(repo.schemas)
        self._schemas = {
            name: _resolved(schemas, name) for name in (SCHEMA, PLATFORM_SCHEMA, TEAM_SCHEMA)
        }
        self._profiles = {
            path.stem: config.read_yaml(path)
            for path in sorted((repo.config / "profiles").glob("*.yaml"))
        }

    @property
    def domain(self) -> str | None:
        """申請で作るアカウントのドメイン（基盤の設定の user_domain）。"""
        return self._platform.user_domain

    def schema(self, kind: Kind) -> dict[str, Any]:
        """この種類の申請のフォーム。スキーマから、変えられる項目だけを取り出す。"""
        if kind.account:
            return self._account_form()
        whole = self._schemas[kind.schema]
        properties = {name: copy.deepcopy(whole["properties"][name]) for name in kind.fields}
        required = [name for name in whole["required"] if name in kind.fields]
        if "networks" in properties:
            # リージョンは、基盤にあるものだけ。項目として並べる。
            network = properties["networks"].pop("additionalProperties")
            properties["networks"]["properties"] = {
                region: {**copy.deepcopy(network), "title": region}
                for region in self._platform.regions
            }
            properties["networks"]["additionalProperties"] = False
        if "toggles" in properties:
            # 画面には、プロファイルの値に、変えた項目を重ねたものを、すべて出す（`initial`）。
            # 出すときに、プロファイルの値と同じ項目を落とす（`merged`）。
            toggles = properties["toggles"]
            toggles["title"] = "切り替え項目"
            toggles["description"] = (
                "プロファイルの値が入っている。変えた項目だけが、プロファイルの値に替わる。"
            )
            toggles["required"] = list(toggles["properties"])
            required.append("toggles")
            # プロファイルを選び直すと、画面が、そのプロファイルの値を入れ直す。
            properties["profile"]["x-presets"] = {
                name: {"toggles": profile["toggles"]} for name, profile in self._profiles.items()
            }
        if "access" in properties and (teams := self._teams()):
            # チームとアプリは、定義のあるものだけ。表示名を添える。
            fields = properties["access"]["items"]["properties"]
            fields["team"]["enum"] = sorted(teams)
            fields["team"]["x-labels"] = {
                name: f"{definition.get('display_name', name)}（{name}）"
                for name, definition in sorted(teams.items())
            }
            applications = {
                f"{name}/{application['name']}": (
                    f"{definition.get('display_name', name)} の "
                    f"{application.get('display_name', application['name'])}"
                    f"（{name}/{application['name']}）"
                )
                for name, definition in sorted(teams.items())
                for application in definition.get("applications", [])
            }
            if applications:
                fields["application"]["enum"] = sorted(applications)
                fields["application"]["x-labels"] = dict(sorted(applications.items()))
        if "purchases" in properties and not kind.platform:
            # リージョンは、基盤にあるものだけ。
            item = properties["purchases"]["items"]["properties"]
            item["location"]["enum"] = list(self._platform.regions)
            properties["purchases"]["title"] = "買う予約"
            properties["purchases"]["description"] = (
                "新しく買う予約。いままでに買ったものは、ここには出ず、変えられない。"
                "出す前に「概算を出す」で、金額を確かめられる。"
            )
        if "private_dns_zones" in properties and kind.append:
            zones = properties["private_dns_zones"]
            suffixes = self._platform.custom_dns_suffixes
            zones["title"] = "作るゾーン"
            zones["description"] = (
                (
                    f"新しく作るゾーンの名前。名前は、{'、'.join(suffixes)} のどれかの下にする"
                    f"（例: shop.{suffixes[0]}）。"
                    if suffixes
                    else "この基盤では、カスタムのゾーンを作れません"
                    "（名前の末尾が決まっていません）。"
                )
                + "ほかの払い出しのゾーンや、基盤の共有のゾーンと重なる名前（同じ名前と、"
                "一方が他方の下にある名前）は使えない。いまあるゾーンは、ここには出ず、変えられない。"
            )
        if kind.new:
            name = (
                {
                    "title": "名前",
                    "description": "チームの名前。英小文字で始まる 3〜20 文字（英小文字、数字、"
                    "ハイフン）。グループの名前に使うので、後から変えられない。",
                    "type": "string",
                    "pattern": config.TEAM_NAME,
                }
                if kind.team
                else {
                    "title": "名前",
                    "description": "払い出しの名前。英小文字で始まる 3〜30 文字（英小文字、数字、"
                    "ハイフン）。リソースの名前に使うので、後から変えられない。",
                    "type": "string",
                    "pattern": config.LANDING_ZONE_NAME,
                }
            )
            properties = {"name": name, **properties}
            required = ["name", *required]
            if not kind.team and self._platform.billing_scope is None:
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
        if "toggles" in kind.fields:
            # 切っておいた項目（しない、なし）は、送られてこない。
            sent = value.get("toggles", {})
            empty = {"boolean": False, "array": []}
            defined = form["properties"]["toggles"]["properties"]
            value["toggles"] = {
                key: sent[key] if key in sent else empty[node.get("type")]
                for key, node in defined.items()
                if key in sent or node.get("type") in empty
            }
        problems = _form_problems(form, value)
        if problems:
            raise Invalid(problems)
        return value

    def initial(self, kind: Kind, current: Mapping[str, Any]) -> dict[str, Any]:
        """フォームに、はじめに入れておく値。いまの内容の、この申請で変えられる項目。"""
        value = {name: current[name] for name in kind.fields if name in current and not kind.append}
        if "toggles" in kind.fields:
            value["toggles"] = self._effective(current)
        return value

    def merged(self, kind: Kind, current: dict[str, Any], value: dict[str, Any]) -> dict[str, Any]:
        """いまの内容の、この申請で変えられる項目だけを、申請の値に置き換える。"""
        if "toggles" in value:
            # 書くのは、プロファイルの値から変えた項目だけ。
            preset = self._profiles[value["profile"]]["toggles"]
            changed = {key: item for key, item in value["toggles"].items() if preset[key] != item}
            value = {name: item for name, item in value.items() if name != "toggles"}
            if changed:
                value["toggles"] = changed
        definition = {name: item for name, item in current.items() if name not in kind.fields}
        if kind.append:
            # いまある項目のあとに、足す。
            value = {
                name: items
                for name in kind.fields
                if (items := [*current.get(name, []), *value.get(name, [])])
            }
        definition.update({name: value[name] for name in kind.fields if name in value})
        if kind.platform:
            # 基盤の設定では、空の一覧（予約がない）は、書かないのと同じ。
            definition = {name: item for name, item in definition.items() if item != []}
        order = list(self._schemas[kind.schema]["properties"])
        return dict(sorted(definition.items(), key=lambda item: order.index(item[0])))

    def problems(
        self,
        kind: Kind,
        name: str,
        definition: dict[str, Any],
        current: Mapping[str, Any] | None = None,
    ) -> list[dict[str, str]]:
        """CI と同じ検証。配布物に入っている設定に、この内容を置いて、確かめる。

        足すだけの申請では、位置を、フォームの中の位置（足す分だけの並び）に直す。
        """
        source = path(kind, name)
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            shutil.copytree(self._repo.config, root / "config")
            shutil.copytree(self._repo.schemas, root / "schemas")
            # 払い出しの定義が指すチームは、`main` にあるもの。
            teams = root / "config" / config.TEAMS_DIR
            shutil.rmtree(teams, ignore_errors=True)
            teams.mkdir()
            for team, team_definition in self._teams().items():
                (teams / f"{team}.yaml").write_text(
                    yaml.safe_dump(dict(team_definition), allow_unicode=True), encoding="utf-8"
                )
            (root / source).write_text(self.render(kind, definition), encoding="utf-8")
            found = validate.validate_config(RepoPaths(root))
        # 配布物の設定は、CI を通っている。ここで見つかる問題は、この内容が起こしたもの。
        # ほかのファイルで見つかった問題（サブスクリプションの重なり、なくしたリージョンを
        # 使っている払い出しなど）には、ファイルの名前を付ける。
        # 基盤の設定は、設定のどのファイルにも響く。払い出しの定義は、払い出しどうしだけ。
        # チームの定義は、払い出しの定義の `access` にも響く。
        scope = _FOLDER if kind.target == "landing_zone" else "config/"
        problems = [
            {"location": problem.location, "message": problem.message}
            if problem.source == source
            else {"location": "", "message": f"{problem.source}: {problem.message}"}
            for problem in found
            if problem.level == "error" and problem.source.startswith(scope)
        ]
        if kind.append:
            offsets = {field: len((current or {}).get(field, [])) for field in kind.fields}
            problems = [
                {**problem, "location": _shifted(problem["location"], offsets)}
                for problem in problems
            ]
        return problems

    def render(self, kind: Kind, definition: Mapping[str, Any]) -> str:
        """設定を、ファイルの中身にする。"""
        header = {"platform": _PLATFORM_HEADER, "team": _TEAM_HEADER}.get(kind.target, _HEADER)
        return header + yaml.safe_dump(
            dict(definition), allow_unicode=True, sort_keys=False, width=1000
        )

    def changes(
        self, kind: Kind, before: Mapping[str, Any] | None, after: Mapping[str, Any]
    ) -> list[Change]:
        """この申請で、何が変わるか。"""
        if kind.account:
            # 作る人。サインインの名前は、ドメインまで付けたもの。
            titles = {
                "display_name": "表示名",
                "upn": "サインインの名前",
                "email": "メールアドレス",
            }
            nodes = {name: {"title": title} for name, title in titles.items() if name in after}
            return _changes(nodes, dict.fromkeys(nodes), {name: after[name] for name in nodes})
        schemas = {name: self._schemas[kind.schema]["properties"][name] for name in kind.fields}
        if "toggles" in kind.fields:
            # 変えた項目の書き方（プロファイルとの差）ではなく、どの値になるかで比べる。
            schemas["toggles"] = {**schemas["toggles"], "title": "切り替え項目"}
            before = before and {**before, "toggles": self._effective(before)}
            after = {**after, "toggles": self._effective(after)}
        return _changes(
            schemas,
            {name: (before or {}).get(name) for name in kind.fields},
            {name: after.get(name) for name in kind.fields},
        )

    def _account_form(self) -> dict[str, Any]:
        """アカウントの作成のフォーム。"""
        properties = {
            "display_name": {
                "title": "表示名",
                "description": "その人の名前（例: 山田 太郎）。",
                "type": "string",
                "minLength": 1,
                "maxLength": 64,
            },
            "name": {
                "title": "サインインの名前",
                "description": "@ の前。英小文字と数字（間に、ピリオド、ハイフン、"
                "アンダースコア）で 1〜40 文字。サインインの名前は "
                f"<これ>@{self.domain or '（ドメイン）'} になり、後から変えられない。",
                "type": "string",
                "pattern": ACCOUNT_NAME,
            },
        }
        return {
            "type": "object",
            "additionalProperties": False,
            "required": list(properties),
            "properties": properties,
        }

    def _effective(self, settings: Mapping[str, Any]) -> dict[str, Any]:
        """この設定で決まる、切り替え項目の値。"""
        return config.effective_toggles(self._profiles[settings["profile"]], settings)


def path(kind: Kind, name: str) -> str:
    """申請が変えるファイルの、リポジトリの中での場所。"""
    if kind.platform:
        return PLATFORM_FILE
    return f"{_TEAM_FOLDER if kind.team else _FOLDER}{name}.yaml"


def _shifted(location: str, offsets: Mapping[str, int]) -> str:
    """定義の中の位置を、足す分だけを並べたフォームの中の位置にする。前からある項目は、一覧の位置。"""
    found = re.fullmatch(r"/([a-z_]+)/(\d+)(/.*)?", location)
    if not found or found[1] not in offsets:
        return location
    index = int(found[2]) - offsets[found[1]]
    return f"/{found[1]}" if index < 0 else f"/{found[1]}/{index}{found[3] or ''}"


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
        if error.validator == "oneOf":
            # どれか 1 つだけを書く項目（チームかアプリか相手の ID か、GitHub かマネージド ID か）。
            titles = error.schema.get("properties", {})
            choices = [
                "と".join(
                    f"「{titles.get(name, {}).get('title', name)}」" for name in choice["required"]
                )
                for choice in error.validator_value
            ]
            which = "どちらか一方" if len(choices) == 2 else "どれか 1 つ"
            message = f"{'か、'.join(choices)}の、{which}を書いてください"
            problems.append({"location": location, "message": message})
        elif error.validator == "not" and set(error.validator_value) == {"required"}:
            # 書いてはいけない項目（リージョンを書かない種類の、リージョン）。
            problems += [
                {"location": f"{location}/{name}", "message": "この種類では、書けません"}
                for name in error.validator_value["required"]
            ]
        elif error.validator in ("required", "dependentRequired"):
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


def _resolved(schemas: Mapping[str, Mapping[str, Any]], name: str) -> dict[str, Any]:
    """スキーマの、ほかの場所への参照（$ref）を、中身に置き換える。画面は、参照をたどらない。"""

    def resolve(node: Any, home: str) -> Any:
        if isinstance(node, list):
            return [resolve(item, home) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            file, _, pointer = node["$ref"].partition("#")
            target: Any = schemas[file or home]
            for part in filter(None, pointer.strip("/").split("/")):
                target = target[part]
            rest = {key: value for key, value in node.items() if key != "$ref"}
            return {**resolve(target, file or home), **resolve(rest, home)}
        return {key: resolve(value, home) for key, value in node.items() if key != "$defs"}

    found: dict[str, Any] = resolve(schemas[name], name)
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
        nested = node.get("properties", {})
        each = node.get("additionalProperties")
        if nested or isinstance(each, dict):
            # 決まった項目と、名前から値への対応（リージョン、タグ）。対応は、名前ごとに比べる。
            names = dict.fromkeys([*(old or {}), *(new or {})]) if isinstance(each, dict) else {}
            named = {key: {**each, "title": key} for key in names if key not in nested}
            found += _changes({**nested, **named}, old, new, title)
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
