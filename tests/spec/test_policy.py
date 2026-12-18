"""本番の階層のポリシーの仕様。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from policy_checks import DEFINITION_API, PolicySpec, comparable, list_assigned

from alzkit import naming
from alzkit.arm import ArmClient
from alzkit.config import Platform

ROLE_ASSIGNMENT_API = "2022-04-01"
DIAGNOSTIC_API = "2021-05-01-preview"
CONTACT_API = "2023-12-01-preview"
PRICING_API = "2024-01-01"
DNS_ZONE_API = "2024-06-01"
# Defender for Cloud のプランのうち、料金がかからないもの。はじめから有効になっている。
FREE_PLANS = {"Discovery", "FoundationalCspm"}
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


@pytest.mark.req("FR-GOV-07", "FR-MGT-06")
def test_platform_subscriptions_send_the_activity_log_to_the_workspace(
    arm: ArmClient, platform: Platform
) -> None:
    """修復で、基盤用サブスクリプションのアクティビティログが保存先へ送られていること。

    サブスクリプションは割り当てより前からあるので、修復タスクを作らないと設定されない。
    """
    workspace = naming.platform_resources(platform)["log_analytics_workspace_id"].lower()
    missing = [
        name
        for name, subscription_id in platform.subscriptions.items()
        if not any(
            (setting["properties"].get("workspaceId") or "").lower() == workspace
            for setting in arm.list(
                f"/subscriptions/{subscription_id}/providers/Microsoft.Insights/diagnosticSettings",
                DIAGNOSTIC_API,
            )
        )
    ]
    assert missing == []


@pytest.mark.req("FR-GOV-07", "FR-SEC-02")
def test_platform_subscriptions_have_the_security_contact(
    arm: ArmClient, platform: Platform
) -> None:
    """修復で、Defender for Cloud のセキュリティ連絡先が設定されていること。"""
    expected = sorted(platform.contacts["security"])
    found = {
        name: sorted(
            address
            for contact in arm.list(
                f"/subscriptions/{subscription_id}/providers/Microsoft.Security/securityContacts",
                CONTACT_API,
            )
            for address in contact["properties"].get("emails", "").split(";")
            if address
        )
        for name, subscription_id in platform.subscriptions.items()
    }
    assert {name: emails for name, emails in found.items() if emails != expected} == {}


@pytest.mark.req("NFR-CST-01")
def test_platform_subscriptions_run_no_paid_defender_plans(
    arm: ArmClient, platform: Platform
) -> None:
    """切り替え項目が無効なら、修復の後も、Defender for Cloud の有料プランが無効であること。"""
    if platform.toggles["defender_paid_plans"]:
        pytest.skip("有料プランを有効にするプロファイル")
    found = {
        name: sorted(
            item["name"]
            for item in arm.list(
                f"/subscriptions/{subscription_id}/providers/Microsoft.Security/pricings",
                PRICING_API,
            )
            if item["properties"]["pricingTier"] != "Free" and item["name"] not in FREE_PLANS
        )
        for name, subscription_id in platform.subscriptions.items()
    }
    assert {name: plans for name, plans in found.items() if plans} == {}


@pytest.mark.req("FR-GOV-02")
def test_platform_resources_pass_the_enforced_guardrails(
    arm: ArmClient, platform: Platform, hierarchies: dict[str, dict[str, Any]]
) -> None:
    """基盤のリソースが、拒否で強制しているポリシーに違反していないこと。

    違反していると、いまは動いていても、次に更新するときに拒否される。
    """
    enforced = {
        item.name.lower()
        for item in list_assigned(arm, hierarchies["root"])
        if item.properties.get("enforcementMode") != "DoNotEnforce"
    }
    subscriptions = list(platform.subscriptions.values())
    rows = arm.graph(
        "policyresources"
        " | where type =~ 'microsoft.policyinsights/policystates'"
        " | where properties.complianceState =~ 'NonCompliant'"
        " | where properties.policyDefinitionAction =~ 'deny'"
        " | project resource = tostring(properties.resourceId),"
        " assignment = tostring(properties.policyAssignmentName),"
        " policy = tostring(properties.policyDefinitionReferenceId)",
        subscriptions=subscriptions,
    )
    violations = sorted(
        (row["resource"], row["assignment"], row["policy"])
        for row in rows
        if row["assignment"].lower() in enforced
    )
    assert violations == []


@pytest.mark.req("FR-NET-09")
def test_dns_policy_registers_into_zones_that_exist(
    arm: ArmClient, platform: Platform, hierarchies: dict[str, dict[str, Any]]
) -> None:
    """Private Endpoint のレコードを登録するポリシーの登録先と、実際にあるゾーンが、一致すること。

    ゾーンが足りないと、修復（レコードの登録）が失敗する。ALZ ライブラリを更新してゾーンが増えたら、
    ここで気づく。
    """
    assigned = {item.key: item for item in list_assigned(arm, hierarchies["root"])}
    dns = assigned[("corp", "Deploy-Private-DNS-Zones")]
    parameters = arm.get(dns.properties["policyDefinitionId"], DEFINITION_API)["properties"][
        "parameters"
    ]
    region = dns.parameter("dnsZoneRegion")
    code = parameters["dnzZoneRegionShortNames"]["defaultValue"][region]
    targeted = {
        name.replace("{regionName}", region).replace("{regionCode}", code)
        for name in parameters["dnsZoneNames"]["defaultValue"].values()
        if name  # 名前が空の項目は、ゾーンを使わないサービス
    }

    group = naming.platform_resources(platform)["dns_resource_group_id"]
    existing = {
        zone["name"]
        for zone in arm.list(f"{group}/providers/Microsoft.Network/privateDnsZones", DNS_ZONE_API)
    }
    assert sorted(targeted - existing) == []
    assert sorted(existing - targeted) == []
