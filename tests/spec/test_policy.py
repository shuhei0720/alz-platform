"""本番の階層のポリシーの仕様。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from policy_checks import PolicySpec, comparable, list_assigned

from alzkit import naming
from alzkit.arm import ArmClient
from alzkit.config import Platform

ROLE_ASSIGNMENT_API = "2022-04-01"
# ログの保存先へ送る設定を、修復で作る割り当て（最上位の管理グループにある）。
SENDS_TO_WORKSPACE = ("Deploy-AzActivity-Log", "Deploy-MDFC-Config-H224")


class TestPolicy(PolicySpec):
    hierarchy_key = "root"


@pytest.mark.req("FR-GOV-03")
def test_real_hierarchy_carries_what_was_verified_on_the_canary(
    arm: ArmClient, hierarchies: dict[str, dict[str, Any]]
) -> None:
    """本番の階層の割り当てが、検証用の階層で確かめたものと同じであること。"""
    live = {
        key: {
            item.key: comparable(item, hierarchy["top_id"])
            for item in list_assigned(arm, hierarchy)
        }
        for key, hierarchy in hierarchies.items()
    }

    assert sorted(live["root"]) == sorted(live["canary"])
    different = [key for key in live["root"] if live["root"][key] != live["canary"][key]]
    assert different == []


@pytest.mark.req("FR-GOV-07", "FR-MGT-01")
def test_remediation_identities_can_use_the_log_workspace(
    arm: ArmClient,
    platform: Platform,
    hierarchies: dict[str, dict[str, Any]],
    eventually: Callable[..., Any],
) -> None:
    """ログの保存先へ送る設定を修復するポリシーの ID が、保存先を対象にしたロールを持つこと。

    ロールがないと、修復タスクは保存先を参照できずに失敗する。
    """
    workspace = naming.platform_resources(platform)["log_analytics_workspace_id"]
    assigned = {item.key: item for item in list_assigned(arm, hierarchies["root"])}
    principals = {name: assigned[("", name)].principal_id for name in SENDS_TO_WORKSPACE}
    assert all(principals.values()), principals

    def check() -> None:
        on_workspace = {
            item["properties"]["principalId"].lower()
            for item in arm.list(
                f"{workspace}/providers/Microsoft.Authorization/roleAssignments",
                ROLE_ASSIGNMENT_API,
                **{"$filter": "atScope()"},
            )
            if item["properties"]["scope"].lower() == workspace.lower()
        }
        missing = [name for name, value in principals.items() if value.lower() not in on_workspace]
        assert missing == []

    eventually(check)
