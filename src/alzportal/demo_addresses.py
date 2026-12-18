"""見本のデータのうち、アドレスのプール。IPAM の代わりに答える中身。

プールは、設定と命名規則から決まるもの。割り当ては、見本の VNet から組み立てる（構成図と同じもの）。
"""

from __future__ import annotations

import ipaddress
from typing import Any

from alzkit import naming
from alzkit.config import Platform

Network = ipaddress.IPv4Network

RESERVATION = "onprem-osaka"
"""見本の予約。大阪の事業所で使っている範囲を、払い出しに使わないようにしてある、という想定。"""
_SINCE = "2026-10-01T09:00:00.0000000Z"


class Pools:
    def __init__(self, platform: Platform) -> None:
        names = naming.platform_resources(platform)
        regions = names["network_regions"]
        root = names["ipam_root_pool_id"]
        whole = [found["ipam_pools"]["region"]["address_prefix"] for found in regions.values()]
        self._pools = [_pool(root, "", "基盤が管理するアドレスの全体", whole)]
        for region, found in regions.items():
            pools = found["ipam_pools"]
            top = pools["region"]["id"]
            self._pools += [
                _pool(top, root, f"{region} のアドレス", [pools["region"]["address_prefix"]]),
                _pool(
                    pools["platform"]["id"],
                    top,
                    f"{region} の基盤用（ハブなど）",
                    [pools["platform"]["address_prefix"]],
                ),
                _pool(
                    pools["landingzones"]["id"],
                    top,
                    f"{region} の払い出し用（スポーク）",
                    [pools["landingzones"]["address_prefix"]],
                ),
            ]
        # 予約は、主なリージョンの払い出し用のプールの、最後の /22。
        primary = regions[platform.primary_region.name]["ipam_pools"]["landingzones"]
        self._reserved_pool = primary["id"]
        last = list(ipaddress.IPv4Network(primary["address_prefix"]).subnets(new_prefix=22))[-1]
        self._reserved = str(last)

    def list(self) -> list[dict[str, Any]]:
        return self._pools

    def associated(self, name: str, vnets: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """プールに結び付いたリソース。下にプールを持たないプールだけが、VNet と予約を持つ。"""
        pool = self._find(name)
        if self._children(pool):
            return []
        space = _networks(pool["properties"]["addressPrefixes"])
        found = [
            _item(pool["id"], vnet["id"], prefix, "")
            for vnet in vnets
            for prefix in vnet["prefixes"] or []
            if any(ipaddress.IPv4Network(prefix).subnet_of(block) for block in space)
        ]
        if pool["id"] == self._reserved_pool:
            reservation = f"{pool['id']}/staticCidrs/{RESERVATION}"
            found.append(
                _item(pool["id"], reservation, self._reserved, "大阪の事業所で使っている範囲")
            )
        return found

    def usage(self, name: str, vnets: list[dict[str, Any]]) -> dict[str, Any]:
        pool = self._find(name)
        space = _networks(pool["properties"]["addressPrefixes"])
        children = self._children(pool)
        taken = _networks(
            [prefix for child in children for prefix in child["properties"]["addressPrefixes"]]
            or [
                prefix
                for item in self.associated(name, vnets)
                for prefix in item["addressPrefixes"]
            ]
        )
        free = _subtract(space, taken)
        return {
            "addressPrefixes": [str(block) for block in space],
            "allocatedAddressPrefixes": [str(block) for block in taken],
            "availableAddressPrefixes": [str(block) for block in free],
            "reservedAddressPrefixes": [],
            "childPools": [
                {
                    "resourceId": child["id"],
                    "addressPrefixes": child["properties"]["addressPrefixes"],
                }
                for child in children
            ],
            # IPAM は、数を文字列で返す。
            "totalNumberOfIPAddresses": str(_count(space)),
            "numberOfAllocatedIPAddresses": str(_count(taken)),
            "numberOfReservedIPAddresses": "0",
            "numberOfAvailableIPAddresses": str(_count(free)),
        }

    def _find(self, name: str) -> dict[str, Any]:
        return next(pool for pool in self._pools if pool["name"].lower() == name.lower())

    def _children(self, pool: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            other for other in self._pools if other["properties"]["parentPoolName"] == pool["name"]
        ]


def _pool(pool_id: str, parent_id: str, description: str, prefixes: list[str]) -> dict[str, Any]:
    return {
        "id": pool_id,
        "name": pool_id.rsplit("/", 1)[-1],
        "properties": {
            "description": description,
            "parentPoolName": parent_id.rsplit("/", 1)[-1],
            "addressPrefixes": prefixes,
        },
    }


def _item(pool_id: str, resource_id: str, prefix: str, description: str) -> dict[str, Any]:
    return {
        "poolId": pool_id,
        "resourceId": resource_id,
        "addressPrefixes": [prefix],
        "description": description,
        "createdAt": _SINCE,
        "totalNumberOfIPAddresses": str(ipaddress.IPv4Network(prefix).num_addresses),
        "numberOfReservedIPAddresses": "0",
        "reservedPrefixes": [],
        "reservationExpiresAt": None,
    }


def _networks(prefixes: list[str]) -> list[Network]:
    return sorted(
        (ipaddress.IPv4Network(prefix) for prefix in prefixes),
        key=lambda block: int(block.network_address),
    )


def _subtract(space: list[Network], taken: list[Network]) -> list[Network]:
    """`space` から `taken` を除いた残り。大きいまとまりにして、アドレスの若い順に返す。"""
    free = list(space)
    for used in taken:
        rest: list[Network] = []
        for block in free:
            if used.subnet_of(block):
                rest += [] if used == block else block.address_exclude(used)
            else:
                rest.append(block)
        free = rest
    return sorted(free, key=lambda block: int(block.network_address))


def _count(blocks: list[Network]) -> int:
    return sum(block.num_addresses for block in blocks)
