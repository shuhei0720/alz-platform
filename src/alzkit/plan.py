"""Terraform の plan（`terraform show -json` の出力）の検査。

- 作り直すと影響が大きい種類のリソースが、意図せず削除・作り直しになるのを止める。
  意図した削除は `config/destroy-allowlist.yaml` に期限つきで書く。
- ロール割り当てが、決めた範囲に収まっていることを確かめる。
"""

from __future__ import annotations

import datetime
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from alzkit import roles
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
    after_unknown: Mapping[str, Any] | None = None

    @property
    def writes(self) -> bool:
        """作成、更新、または作り直し。"""
        return "create" in self.actions or "update" in self.actions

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
            after_unknown=item["change"].get("after_unknown"),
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


# --- ロール割り当て ---------------------------------------------------------

ROLE_ASSIGNMENT_TYPE = "Microsoft.Authorization/roleAssignments"
# 自分で自分の権限を広げられるロール。CI 用の ID には与えない。
OWNER_LIKE_ROLES = frozenset({roles.OWNER, roles.USER_ACCESS_ADMINISTRATOR})


@dataclass(frozen=True)
class PlannedRoleAssignment:
    address: str
    role: str | None
    """ロール定義の ID（GUID）。plan の時点で決まっていなければ None。"""
    has_condition: bool


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def role_assignments(changes: list[Change]) -> list[PlannedRoleAssignment]:
    """plan が作成・更新するロール割り当て。"""
    found: list[PlannedRoleAssignment] = []
    for change in changes:
        if change.arm_type != ROLE_ASSIGNMENT_TYPE or not change.writes:
            continue
        properties = _mapping(_mapping(_mapping(change.after).get("body")).get("properties"))
        unknown_body = _mapping(change.after_unknown).get("body")
        unknown = _mapping(_mapping(unknown_body).get("properties"))
        role_definition_id = properties.get("roleDefinitionId")
        found.append(
            PlannedRoleAssignment(
                address=change.address,
                role=(
                    role_definition_id.rsplit("/", 1)[-1].lower()
                    if isinstance(role_definition_id, str)
                    else None
                ),
                # 条件の中身が apply の後に決まる場合も、条件があるものとして扱う。
                has_condition=bool(properties.get("condition"))
                or unknown.get("condition") is True
                or unknown_body is True,
            )
        )
    return found


def owner_like(assignments: list[PlannedRoleAssignment]) -> list[PlannedRoleAssignment]:
    """所有者に相当するロールの割り当て。ロールが決まっていないものも含める。"""
    return [item for item in assignments if item.role is None or item.role in OWNER_LIKE_ROLES]


def unconditional_delegations(
    assignments: list[PlannedRoleAssignment],
) -> list[PlannedRoleAssignment]:
    """ロールを割り当てる権限を、条件なしで与えるもの。"""
    return [
        item
        for item in assignments
        if item.role == roles.RBAC_ADMINISTRATOR and not item.has_condition
    ]


def outside_allowlist(
    assignments: list[PlannedRoleAssignment], allowed: frozenset[str] | set[str]
) -> list[PlannedRoleAssignment]:
    """許可したロール以外の割り当て。ロールが決まっていないものも含める。"""
    return [item for item in assignments if item.role is None or item.role not in allowed]
