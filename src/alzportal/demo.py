"""見本のデータ。Azure にも GitHub にもつながずに、ポータルを動かす。

画面を通したテスト（tests/e2e）と、手元での確認に使う。`python -m alzportal --demo` で起動する。
本物と同じコードを通すため、差し替えるのは通信だけにする。
Azure への問い合わせに、ここのデータで答える。
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import Request

from alzkit import roles
from alzkit.config import Platform
from alzportal.auth import Principal, encode_principal

PERSONA_COOKIE = "demo_user"
STATES = {"deployed": "基盤がある", "none": "基盤がない"}


@dataclass(frozen=True)
class Persona:
    key: str
    label: str
    principal: Principal


PERSONAS = [
    Persona(
        "sato",
        "利用者（営業ポータルの責任者）",
        Principal("11111111-1111-4111-8111-111111111111", "佐藤 花子", "sato@example.com", False),
    ),
    Persona(
        "suzuki",
        "利用者（採用サイトの開発者）",
        Principal("22222222-2222-4222-8222-222222222222", "鈴木 一郎", "suzuki@example.com", False),
    ),
    Persona(
        "tanaka",
        "基盤管理者",
        Principal("33333333-3333-4333-8333-333333333333", "田中 恵", "tanaka@example.com", True),
    ),
    Persona(
        "yamada",
        "サブスクリプションを持たない人",
        Principal("44444444-4444-4444-8444-444444444444", "山田 太郎", "yamada@example.com", False),
    ),
]
BY_KEY = {persona.key: persona for persona in PERSONAS}

# 払い出しの定義（config/landing-zones/ に当たるもの）。
LANDING_ZONES: dict[str, dict[str, Any]] = {
    "sales-portal": {
        "display_name": "営業ポータル",
        "owner": "sato@example.com",
        "management_group": "corp",
        "subscription_id": "aaaaaaaa-0000-4000-8000-000000000001",
        "budget": 30000,
    },
    "data-lab": {
        "display_name": "データ分析基盤",
        "owner": "sato@example.com",
        "management_group": "corp",
        "budget": 80000,
    },
    "recruit-site": {
        "display_name": "採用サイト",
        "owner": "suzuki@example.com",
        "management_group": "online",
        "budget": 15000,
    },
}

# 払い出したサブスクリプション。(ID, Azure での名前, 管理グループ)
_LANDING_ZONE_SUBSCRIPTIONS = [
    ("aaaaaaaa-0000-4000-8000-000000000001", "サブスクリプション 3", "Corp"),
    ("aaaaaaaa-0000-4000-8000-000000000002", "{root}-data-lab", "Corp"),
    ("aaaaaaaa-0000-4000-8000-000000000003", "{root}-recruit-site", "Online"),
]
_PLATFORM_GROUPS = {
    "management": "Management",
    "connectivity": "Connectivity",
    "security": "Security",
}

# だれが、どのサブスクリプションで、どのロールを持つか。
# (人, サブスクリプション ID, ロール, 範囲の続き)
_ASSIGNMENTS = [
    ("sato", "aaaaaaaa-0000-4000-8000-000000000001", roles.OWNER, ""),
    ("sato", "aaaaaaaa-0000-4000-8000-000000000002", roles.READER, ""),
    ("suzuki", "aaaaaaaa-0000-4000-8000-000000000003", roles.CONTRIBUTOR, ""),
    # リソースグループだけへの割り当て。サブスクリプションを見られる根拠にはならない。
    (
        "suzuki",
        "aaaaaaaa-0000-4000-8000-000000000001",
        roles.CONTRIBUTOR,
        "/resourceGroups/rg-shared",
    ),
]

_ASSIGNED_TO = re.compile(r"assignedTo\('([0-9a-f-]+)'\)")
_ASSIGNMENTS_PATH = re.compile(
    r"^/subscriptions/([0-9a-f-]+)/providers/Microsoft\.Authorization/roleAssignments$"
)


class DemoCredential:
    """Azure につながないので、トークンは使われない。"""

    def get_token(self, *scopes: str) -> Any:
        @dataclass
        class Token:
            token: str = "demo"
            expires_on: int = int(time.time()) + 3600

        return Token()


class DemoAzure:
    """Azure Resource Manager の代わりに答える。"""

    def __init__(self, platform: Platform) -> None:
        self._platform = platform
        self.state = "deployed"
        """いま答えている基盤の状態。`STATES` のどれか。"""

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    # --- データ -------------------------------------------------------------

    def subscriptions(self) -> list[dict[str, Any]]:
        root = self._platform.root_id
        top = {"displayName": self._platform.root_display_name, "name": root}
        rows = [
            {
                "id": subscription_id,
                "name": f"サブスクリプション（{role}）",
                "state": "Enabled",
                "groups": self._chain(_PLATFORM_GROUPS.get(role, role), "Platform", top),
            }
            for role, subscription_id in self._platform.subscriptions.items()
        ]
        rows += [
            {
                "id": subscription_id,
                "name": name.format(root=root),
                "state": "Enabled",
                "groups": self._chain(group, "Landing zones", top),
            }
            for subscription_id, name, group in _LANDING_ZONE_SUBSCRIPTIONS
        ]
        if self.state == "none":
            # 基盤がない間、サブスクリプションは最上位の管理グループの直下にある。
            rows = [{**row, "groups": [top]} for row in rows]
        return sorted(rows, key=lambda row: row["name"])

    def management_groups(self) -> list[dict[str, Any]]:
        root = self._platform.root_id
        if self.state == "none":
            return [{"name": root}]
        children = ("platform", "management", "connectivity", "security", "landingzones", "corp")
        return [{"name": root}, *({"name": f"{root}-{child}"} for child in children)]

    def role_assignments(self, subscription_id: str, object_id: str) -> list[dict[str, Any]]:
        scope = f"/subscriptions/{subscription_id}"
        return [
            {
                "properties": {
                    "scope": scope + suffix,
                    "roleDefinitionId": f"{scope}{roles.definition_id(role)}",
                    "principalId": object_id,
                }
            }
            for persona, target, role, suffix in _ASSIGNMENTS
            if target == subscription_id and BY_KEY[persona].principal.object_id == object_id
        ]

    # --- 通信の代わり -------------------------------------------------------

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/providers/Microsoft.ResourceGraph/resources":
            query = json.loads(request.content)["query"]
            if "alzportal:subscriptions" in query:
                return _json({"data": self.subscriptions()})
            if "alzportal:management-groups" in query:
                return _json({"data": self.management_groups()})
        assignments = _ASSIGNMENTS_PATH.match(path)
        if assignments:
            object_id = _ASSIGNED_TO.search(request.url.params.get("$filter", ""))
            if object_id:
                return _json(
                    {"value": self.role_assignments(assignments.group(1), object_id.group(1))}
                )
        return _json({"error": {"code": "NotInDemo", "message": f"見本にない: {path}"}}, 404)

    @staticmethod
    def _chain(*groups: str | dict[str, str]) -> list[dict[str, str]]:
        return [
            group if isinstance(group, dict) else {"displayName": group, "name": group.lower()}
            for group in groups
        ]


def persona_of(request: Request) -> Persona:
    return BY_KEY.get(request.cookies.get(PERSONA_COOKIE, ""), PERSONAS[0])


def principal_header(request: Request) -> str:
    return encode_principal(persona_of(request).principal)


class Demo:
    """見本のデータでの起動を、画面から操作するための窓口。役と、基盤の状態を切り替える。"""

    def __init__(self, azure: DemoAzure, forget: Callable[[], None]) -> None:
        self._azure = azure
        self._forget = forget

    def describe(self, request: Request) -> dict[str, Any]:
        return {
            "personas": [
                {"key": p.key, "label": p.label, "name": p.principal.name} for p in PERSONAS
            ],
            "persona": persona_of(request).key,
            "persona_cookie": PERSONA_COOKIE,
            "states": [{"key": key, "label": label} for key, label in STATES.items()],
            "state": self._azure.state,
        }

    def set_state(self, state: str) -> None:
        if state not in STATES:
            raise ValueError(f"状態は {', '.join(STATES)} のどれか: {state}")
        self._azure.state = state
        # 覚えている読み取り結果を捨てる。捨てないと、切り替えが 1 分ほど画面に出ない。
        self._forget()


def _json(body: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)
