"""Terraform の plan（`terraform show -json` の出力）の検査。

作り直すと影響が大きい種類のリソースが、意図せず削除・作り直しになるのを止める。
意図した削除は `config/destroy-allowlist.yaml` に期限つきで書く。
"""

from __future__ import annotations

import datetime
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from alzkit.config import read_yaml

# 削除・作り直しを既定で禁止する ARM のリソース種類。
PROTECTED_TYPES = frozenset(
    {
        "Microsoft.KeyVault/vaults",
        "Microsoft.ManagedIdentity/userAssignedIdentities",
        "Microsoft.Management/managementGroups",
        "Microsoft.Network/azureFirewalls",
        "Microsoft.Network/networkManagers",
        "Microsoft.Network/networkManagers/ipamPools",
        "Microsoft.Network/privateDnsZones",
        "Microsoft.Network/virtualNetworks",
        "Microsoft.OperationalInsights/workspaces",
        "Microsoft.Storage/storageAccounts",
        "Microsoft.Subscription/aliases",
    }
)


@dataclass(frozen=True)
class Change:
    address: str
    terraform_type: str
    actions: tuple[str, ...]
    before: Mapping[str, Any] | None
    after: Mapping[str, Any] | None

    @property
    def arm_type(self) -> str | None:
        """azapi のリソースなら ARM の種類（API バージョンを除く）。"""
        for state in (self.before, self.after):
            if state and isinstance(state.get("type"), str) and "@" in state["type"]:
                return state["type"].split("@", 1)[0]
        return None

    @property
    def destroys(self) -> bool:
        """削除、または作り直し（削除してから作成）。"""
        return "delete" in self.actions


def read_changes(plan: Mapping[str, Any]) -> list[Change]:
    return [
        Change(
            address=item["address"],
            terraform_type=item["type"],
            actions=tuple(item["change"]["actions"]),
            before=item["change"].get("before"),
            after=item["change"].get("after"),
        )
        for item in plan.get("resource_changes", [])
    ]


def load_changes(path: Path) -> list[Change]:
    return read_changes(json.loads(path.read_text(encoding="utf-8")))


@dataclass(frozen=True)
class Allowance:
    address: str
    until: datetime.date
    reason: str


def load_allowlist(path: Path) -> list[Allowance]:
    if not path.is_file():
        return []
    data = read_yaml(path) or {}
    return [
        Allowance(
            address=entry["address"],
            until=datetime.date.fromisoformat(str(entry["until"])),
            reason=entry["reason"],
        )
        for entry in data.get("allow") or []
    ]


def unexpected_destroys(
    changes: list[Change], allowlist: list[Allowance], today: datetime.date
) -> list[Change]:
    """保護対象の削除・作り直しのうち、有効な許可がないもの。"""
    allowed = {entry.address for entry in allowlist if entry.until >= today}
    return [
        change
        for change in changes
        if change.destroys and change.arm_type in PROTECTED_TYPES and change.address not in allowed
    ]
