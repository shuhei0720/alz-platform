"""管理グループの階層と、基盤用サブスクリプションの配置の仕様。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from alzkit import naming
from alzkit.arm import ArmClient
from alzkit.config import Platform

MANAGEMENT_GROUP_API = "2023-04-01"
GROUP_TYPE = "microsoft.management/managementgroups"
SUBSCRIPTION_TYPE = "microsoft.management/managementgroups/subscriptions"


def _parents(items: list[dict[str, Any]], kind: str) -> dict[str, str]:
    """名前（管理グループ ID かサブスクリプション ID）から、親の管理グループ ID への対応。"""
    return {
        item["name"].lower(): item["properties"]["parent"]["id"].rsplit("/", 1)[-1].lower()
        for item in items
        if item["type"].lower() == kind
    }


@pytest.mark.req("FR-GOV-01", "FR-GOV-03")
@pytest.mark.parametrize("hierarchy_key", ["root", "canary"])
def test_hierarchy_is_exactly_what_the_config_says(
    hierarchy_key: str,
    hierarchies: dict[str, dict[str, Any]],
    descendants: Callable[[str], list[dict[str, Any]]],
    eventually: Callable[..., Any],
) -> None:
    """最上位の下にある管理グループが、設定どおりの親子関係で、過不足なくあること。"""
    hierarchy = hierarchies[hierarchy_key]
    expected = {group["id"]: group["parent_id"] for group in hierarchy["groups"].values()}

    def check() -> None:
        assert _parents(descendants(hierarchy["top_id"]), GROUP_TYPE) == expected

    eventually(check)


@pytest.mark.req("FR-GOV-01")
@pytest.mark.parametrize("hierarchy_key", ["root", "canary"])
def test_groups_carry_their_display_names(
    hierarchy_key: str, arm: ArmClient, hierarchies: dict[str, dict[str, Any]]
) -> None:
    for group in hierarchies[hierarchy_key]["groups"].values():
        live = arm.get(group["resource_id"], MANAGEMENT_GROUP_API)
        assert live["properties"]["displayName"] == group["display_name"], group["id"]


@pytest.mark.req("FR-GOV-01")
def test_platform_subscriptions_sit_in_their_groups(
    platform: Platform,
    hierarchies: dict[str, dict[str, Any]],
    descendants: Callable[[str], list[dict[str, Any]]],
    eventually: Callable[..., Any],
) -> None:
    """基盤用サブスクリプションが、設定どおりの管理グループの直下にあること。"""
    hierarchy = hierarchies["root"]
    expected = {
        subscription_id.lower(): group["id"]
        for group in hierarchy["groups"].values()
        for subscription_id in group["subscriptions"].values()
    }
    assert set(expected) == {value.lower() for value in platform.subscriptions.values()}

    def check() -> None:
        live = _parents(descendants(hierarchy["top_id"]), SUBSCRIPTION_TYPE)
        assert {key: live.get(key) for key in expected} == expected

    eventually(check)


@pytest.mark.req("FR-GOV-03")
def test_canary_hierarchy_holds_no_subscriptions(
    hierarchies: dict[str, dict[str, Any]], descendants: Callable[[str], list[dict[str, Any]]]
) -> None:
    """検証用の階層に、サブスクリプションを置いていないこと。ポリシーの確認だけに使う。"""
    live = _parents(descendants(hierarchies["canary"]["top_id"]), SUBSCRIPTION_TYPE)

    assert live == {}


@pytest.mark.req("FR-GOV-01")
def test_no_resource_sits_directly_in_groups_that_only_group_others(
    platform: Platform,
    hierarchies: dict[str, dict[str, Any]],
    descendants: Callable[[str], list[dict[str, Any]]],
) -> None:
    """子を持つ管理グループ（platform、landingzones）の直下に、サブスクリプションを置かないこと。"""
    hierarchy = hierarchies["root"]
    has_children = {group["parent_id"] for group in hierarchy["groups"].values()}
    live = _parents(descendants(hierarchy["top_id"]), SUBSCRIPTION_TYPE)

    misplaced = {
        subscription_id: parent
        for subscription_id, parent in live.items()
        if parent in has_children and parent != hierarchy["top_id"]
    }
    assert misplaced == {}


@pytest.mark.req("FR-IAM-04")
def test_only_the_bootstrap_identity_owns_the_groups_it_created(
    arm: ArmClient,
    platform: Platform,
    hierarchies: dict[str, dict[str, Any]],
    granted: Callable[[str], list[Any]],
) -> None:
    """管理グループを作った ID（bootstrap）以外の CI 用の ID が、所有者になっていないこと。

    管理グループを作った ID は、Azure の仕様でその管理グループの所有者になる。
    それ以外の経路で所有者が増えていないことを確かめる。
    """
    from alzkit import roles

    for name in ("plan", "governance"):
        identity = arm.get(naming.cicd_identity_id(platform, name), "2023-01-31")
        owned = [
            item.scope
            for item in granted(identity["properties"]["principalId"])
            if item.role in {roles.OWNER, roles.USER_ACCESS_ADMINISTRATOR}
        ]
        assert owned == [], name
