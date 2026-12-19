"""台帳: サブスクリプションの一覧（FR-PRT-30）。

Azure にあるサブスクリプション（Resource Graph）に、払い出しの定義（`main` の
config/landing-zones/）、IPAM の割り当て、承認された申請を重ねて、1 行にまとめる。
ポータルは、台帳を別に持たない。Azure と定義が正で、台帳はそれを並べて見せるだけ。

- 見せるのは、その人が見られるサブスクリプションだけ（ホームと同じ）。基盤管理者には、すべてと、
  定義はあるが Azure にまだないもの（作成待ち）も見せる。
- 費用は、画面が、ホームと同じ要約（/api/insights）を重ねる。ここでは読まない。
- 置き場所は、定義の払い出し先（廃止なら廃止用）から決まる管理グループと、Azure での管理グループを
  比べる。違えば、印を付ける（払い出しのパイプラインがまだ動いていない、手で動かした、など）。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from alzkit import naming
from alzkit.arm import ArmError
from alzkit.config import Platform
from alzportal.auth import Principal
from alzportal.directory import Directory, Subscription

# 状態。上にあるものほど強い（1 つの行に、1 つだけ付ける）。
PENDING = "pending"
"""定義はあるが、Azure にまだない。"""
REMOVING = "removing"
"""取り消し（`removed: true`）を書いた。払い出しで作ったものを消している。"""
DECOMMISSIONED = "decommissioned"
DISABLED = "disabled"
"""Azure で、有効でない（無効、期限切れなど）。"""
ACTIVE = "active"

Allocations = Callable[[], list[dict[str, Any]]]
"""IPAM の、VNet への割り当て（alzportal.addresses の allocations）を返す関数。"""
History = Callable[[Principal], Mapping[str, list[dict[str, Any]]]]
"""払い出しごとの、承認された申請を返す関数（alzportal.requests の approved）。"""


class Ledger:
    def __init__(
        self,
        platform: Platform,
        directory: Directory,
        allocations: Allocations,
        history: History,
    ) -> None:
        self._platform = platform
        self._directory = directory
        self._allocations = allocations
        self._history = history

    def subscriptions(self, principal: Principal) -> list[dict[str, Any]]:
        """台帳の行。見られるサブスクリプションと、基盤管理者には作成待ちの定義。表示名の順。"""
        definitions = self._directory.definitions()
        networks = self._networks()
        history = self._history(principal)
        # 基盤がない間は、どれも最上位の管理グループの直下にある。置き場所の違いは知らせない。
        deployed = self._directory.deployed()
        rows = [
            self._row(item, definitions.get(item.landing_zone), networks, history, deployed)
            for item in self._directory.visible_to(principal)
        ]
        if principal.admin:
            found = {row["landing_zone"] for row in rows}
            for name, definition in definitions.items():
                if name not in found:
                    rows.append(self._waiting(name, definition, history))
        rows.sort(key=lambda row: (row["display_name"], row["landing_zone"], row["id"]))
        return rows

    def _row(
        self,
        item: Subscription,
        definition: Mapping[str, Any] | None,
        networks: Mapping[str, list[dict[str, Any]]],
        history: Mapping[str, list[dict[str, Any]]],
        deployed: bool,
    ) -> dict[str, Any]:
        row: dict[str, Any] = {
            "id": item.id,
            "name": item.name,
            "display_name": item.display_name,
            "kind": item.kind,
            "landing_zone": item.landing_zone,
            "management_group": item.management_group,
            "level": item.level,
            "can_request": item.can_request,
            "status": ACTIVE if item.state in ("", "Enabled") else DISABLED,
            "azure_state": item.state,
            "misplaced": False,
            **_described(definition),
            "vnets": networks.get(item.id, []),
            "requests": history.get(item.landing_zone, []) if item.landing_zone else [],
        }
        if definition is not None:
            expected = naming.landing_zone(self._platform, item.landing_zone, definition, item.id)
            wanted = expected["management_group_id"].lower()
            row["misplaced"] = deployed and item.group_id.lower() != wanted
            if definition.get("removed"):
                row["status"] = REMOVING
            elif definition.get("decommissioned"):
                row["status"] = DECOMMISSIONED
        return row

    def _waiting(
        self,
        name: str,
        definition: Mapping[str, Any],
        history: Mapping[str, list[dict[str, Any]]],
    ) -> dict[str, Any]:
        """定義はあるが、Azure にまだないもの。新しく作るものは、作られるまで ID がない。"""
        return {
            "id": definition.get("subscription_id", ""),
            "name": "",
            "display_name": definition["display_name"],
            "kind": "landing-zone",
            "landing_zone": name,
            "management_group": "",
            "level": "admin",
            "can_request": False,
            "status": PENDING,
            "azure_state": "",
            "misplaced": False,
            **_described(definition),
            "vnets": [],
            "requests": history.get(name, []),
        }

    def _networks(self) -> dict[str, list[dict[str, Any]]]:
        """サブスクリプションごとの、IPAM が割り当てた VNet。IPAM を読めなければ、空。"""
        try:
            allocations = self._allocations()
        except ArmError:
            return {}
        found: dict[str, list[dict[str, Any]]] = {}
        for item in allocations:
            found.setdefault(item["subscription_id"].lower(), []).append(
                {"name": item["name"], "prefixes": item["prefixes"]}
            )
        return found


def _described(definition: Mapping[str, Any] | None) -> dict[str, Any]:
    """定義の要点。定義のないもの（基盤用など）は、空。理由の文は出さない（申請に残っている）。"""
    found = definition or {}
    return {
        "placement": found.get("management_group", ""),
        "owner": found.get("owner", ""),
        "workload": found.get("workload", ""),
        "budget": found.get("budget"),
        "access": [
            {key: value for key, value in item.items() if key in ("team", "principal_id", "role")}
            for item in found.get("access", [])
        ],
        "networks": [
            {"region": region, "size": network["size"], "subnets": len(network.get("subnets", []))}
            for region, network in sorted(found.get("networks", {}).items())
        ],
        # None は、全体の既定のまま（書いていない）。
        "defender_plans": found.get("defender_plans"),
        "exemptions": [
            {"name": item["name"], "expires": str(item.get("expires") or "")}
            for item in found.get("exemptions", [])
        ],
        "purchases": [
            {key: item[key] for key in ("name", "resource_type", "sku", "quantity", "term")}
            for item in found.get("purchases", [])
        ],
    }
