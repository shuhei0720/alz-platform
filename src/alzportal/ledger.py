"""台帳: サブスクリプションの一覧（FR-PRT-30）と、Private DNS ゾーンの一覧（FR-PRT-31）。

Azure にあるサブスクリプション（Resource Graph）に、払い出しの定義（`main` の
config/landing-zones/）、IPAM の割り当て、承認された申請を重ねて、1 行にまとめる。
ポータルは、台帳を別に持たない。Azure と定義が正で、台帳はそれを並べて見せるだけ。

- 見せるのは、その人が見られるサブスクリプションだけ（ホームと同じ）。基盤管理者には、すべてと、
  定義はあるが Azure にまだないもの（作成待ち）も見せる。
- 費用は、画面が、ホームと同じ要約（/api/insights）を重ねる。ここでは読まない。
- 置き場所は、定義の払い出し先（廃止なら廃止用）から決まる管理グループと、Azure での管理グループを
  比べる。違えば、印を付ける（払い出しのパイプラインがまだ動いていない、手で動かした、など）。

Private DNS ゾーンは、Azure にあるもの（Resource Graph）に、払い出しの定義の private_dns_zones を
重ねる。区分は 3 つ（docs/design/DES-005-network.md の 6 章）。

- 基盤の共有（Private Link 用）。だれでも見られる
- カスタム（申請で作るもの。接続用サブスクリプションの専用のリソースグループにある）
- サービスが作ったもの（スポークのサブスクリプションにある。ハブへのリンクは、ポリシーが作る）

カスタムとサービスが作ったものは、その払い出しを見られる人にだけ見せる。基盤管理者には、
どれにも当てはまらないもの（基盤用のサブスクリプションにあるものなど）も見せる。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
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

# Private DNS ゾーンの区分。
SHARED = "shared"
CUSTOM = "custom"
SERVICE = "service"
OTHER = "other"
_ORDER = (CUSTOM, SERVICE, SHARED, OTHER)

# 問い合わせの先頭の注釈は、見本のデータでの起動が、どの問い合わせかを見分けるのに使う。
ZONES_QUERY = """// alzportal:private-dns-zones
resources
| where type =~ 'microsoft.network/privatednszones'
| project id = tolower(id), name = tolower(name), subscription_id = tolower(subscriptionId),
          landing_zone = tostring(tags.landing_zone),
          record_sets = toint(properties.numberOfRecordSets)"""

LINKS_QUERY = """// alzportal:private-dns-links
resources
| where type =~ 'microsoft.network/privatednszones/virtualnetworklinks'
| extend found = tolower(id)
| project zone = substring(found, 0, indexof(found, '/virtualnetworklinks/')), name,
          network = tolower(tostring(properties.virtualNetwork.id))"""

Graph = Callable[[str], list[dict[str, Any]]]
"""Resource Graph の問い合わせの結果を返す関数（alzportal.directory の graph）。"""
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
        graph: Graph,
    ) -> None:
        self._platform = platform
        self._directory = directory
        self._allocations = allocations
        self._history = history
        self._graph = graph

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

    def dns(self, principal: Principal) -> dict[str, Any]:
        """Private DNS ゾーンの台帳。見られるゾーンと、カスタムのゾーンの名前の決まり。

        行は、区分（カスタム、サービスが作ったもの、共有、その他）、名前の順。
        """
        resources = naming.platform_resources(self._platform)
        shared_group = resources["dns_resource_group_id"].lower() + "/"
        custom_group = resources["custom_dns_resource_group_id"].lower() + "/"
        hubs = {
            region: found["hub_virtual_network_id"].lower()
            for region, found in resources["network_regions"].items()
        }
        definitions = self._directory.definitions()
        visible = self._directory.visible_to(principal)
        landing_zones = {item.id.lower(): item.landing_zone for item in self._directory.all()}
        mine = {item.landing_zone: item for item in visible if item.landing_zone}
        seen = {item.id.lower() for item in visible}
        links: dict[str, list[dict[str, str]]] = {}
        for link in self._graph(LINKS_QUERY):
            links.setdefault(link["zone"], []).append(link)

        rows = []
        made: set[tuple[str, str]] = set()
        for zone in self._graph(ZONES_QUERY):
            if zone["id"].startswith(shared_group):
                category, owner = SHARED, ""
            elif zone["id"].startswith(custom_group):
                category, owner = CUSTOM, zone.get("landing_zone") or ""
                made.add((owner, zone["name"]))
            elif landing_zones.get(zone["subscription_id"]):
                category, owner = SERVICE, landing_zones[zone["subscription_id"]]
            else:
                category, owner = OTHER, ""
            if not principal.admin and (
                category == OTHER
                or (category == CUSTOM and owner not in mine)
                or (category == SERVICE and zone["subscription_id"] not in seen)
            ):
                continue
            definition = definitions.get(owner) or {}
            status = ACTIVE
            if category == CUSTOM and (
                definition.get("removed") or zone["name"] not in _zones(definition)
            ):
                # 定義から外した（または取り消した）。次の apply で消える。
                status = REMOVING
            rows.append(
                {
                    **self._zone(principal, category, owner, definition, mine),
                    "id": zone["id"],
                    "name": zone["name"],
                    "subscription_id": zone["subscription_id"],
                    "status": status,
                    # レコードの数は、ゾーンに必ずある SOA を数えない。
                    "records": max((zone.get("record_sets") or 1) - 1, 0),
                    **_linked(links.get(zone["id"], []), hubs, category, seen, principal.admin),
                }
            )
        # 定義にあるのに、Azure にまだないカスタムのゾーン（作成待ち）。
        for owner, definition in definitions.items():
            if definition.get("removed") or not (principal.admin or owner in mine):
                continue
            for name in _zones(definition):
                if (owner, name) in made:
                    continue
                rows.append(
                    {
                        **self._zone(principal, CUSTOM, owner, definition, mine),
                        "id": "",
                        "name": name,
                        "subscription_id": self._platform.subscriptions["connectivity"],
                        "status": PENDING,
                        "records": None,
                        **_linked([], hubs, CUSTOM, seen, principal.admin),
                    }
                )
        rows.sort(key=lambda row: (_ORDER.index(row["category"]), row["name"], row["id"]))
        return {
            "zones": rows,
            "suffixes": list(self._platform.custom_dns_suffixes),
            "regions": list(hubs),
        }

    @staticmethod
    def _zone(
        principal: Principal,
        category: str,
        owner: str,
        definition: Mapping[str, Any],
        mine: Mapping[str, Subscription],
    ) -> dict[str, Any]:
        """ゾーンの持ち主（払い出し）。持ち主のないもの（共有、その他）は、空。"""
        found = mine.get(owner)
        return {
            "category": category,
            "landing_zone": owner,
            "display_name": definition.get("display_name", "") if owner else "",
            # ゾーンを足す申請は、カスタムのゾーンを作れる払い出しの、申請できる人だけ。
            "can_request": bool(
                owner
                and found is not None
                and found.can_request
                and definition.get("management_group") in ("corp", "online")
                and not definition.get("removed")
                and not definition.get("decommissioned")
            ),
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
        "private_dns_zones": list(found.get("private_dns_zones", [])),
    }


def _zones(definition: Mapping[str, Any]) -> list[str]:
    """定義のカスタムの Private DNS ゾーン。名前は、小文字にそろえる。"""
    return [str(name).lower() for name in definition.get("private_dns_zones", [])]


def _linked(
    links: Iterable[Mapping[str, str]],
    hubs: Mapping[str, str],
    category: str,
    seen: set[str],
    admin: bool,
) -> dict[str, Any]:
    """ゾーンのリンク。ハブへのリンクと、見られるサブスクリプションの VNet へのリンク。

    ほかの払い出しの VNet の名前は、利用者には見せない（数だけ）。ハブへのリンクを確かめるのは、
    カスタムと、サービスが作ったものだけ（共有のゾーンは、ハブではなくスポークにリンクする）。
    """
    regions = {network: region for region, network in hubs.items()}
    shown, others = [], 0
    for link in links:
        network = link["network"]
        subscription = network.split("/")[2] if network.startswith("/subscriptions/") else ""
        if admin or network in regions or subscription in seen:
            shown.append(
                {
                    "name": link["name"],
                    "network": network.rsplit("/", 1)[-1],
                    "hub": regions.get(network, ""),
                }
            )
        else:
            others += 1
    shown.sort(key=lambda item: (item["hub"] == "", item["network"], item["name"]))
    linked = {item["hub"] for item in shown if item["hub"]}
    return {
        "links": shown,
        "other_links": others,
        "missing_hubs": [region for region in hubs if region not in linked]
        if category in (CUSTOM, SERVICE)
        else [],
    }
