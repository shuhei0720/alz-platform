from __future__ import annotations

import pytest

from alzkit import config, naming
from alzkit.paths import RepoPaths


def _platform(repo: RepoPaths) -> config.Platform:
    return config.load(repo.config)


def test_control_plane_names_follow_the_convention(repo: RepoPaths) -> None:
    platform = _platform(repo)
    control = naming.control_plane(platform)

    assert control.subscription_id == platform.control_plane_subscription_id
    assert control.location == "japaneast"
    assert control.resource_group_name == "rg-alz-control-jpe"
    assert control.resource_group_id.endswith("/resourceGroups/rg-alz-control-jpe")
    assert control.state_storage_account_id.endswith(
        f"/providers/Microsoft.Storage/storageAccounts/{control.state_storage_account_name}"
    )


def test_storage_account_name_is_valid_and_stable(repo: RepoPaths) -> None:
    """ストレージアカウント名は 3〜24 文字の英小文字と数字。同じ入力から同じ名前になる。"""
    platform = _platform(repo)
    name = naming.control_plane(platform).state_storage_account_name

    assert name == naming.control_plane(platform).state_storage_account_name
    assert name.startswith("stalztf")
    assert 3 <= len(name) <= 24
    assert name.isalnum() and name == name.lower()


def test_storage_account_name_fits_with_the_longest_root_id(repo: RepoPaths) -> None:
    from dataclasses import replace

    platform = replace(_platform(repo), root_id="a" * 10)
    assert len(naming.control_plane(platform).state_storage_account_name) <= 24


def test_cicd_identity_names_match_environment_names(repo: RepoPaths) -> None:
    platform = _platform(repo)

    assert naming.cicd_identity_name(platform, "plan") == "id-alz-cicd-plan"
    assert naming.cicd_identity_id(platform, "bootstrap").endswith(
        "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-alz-cicd-bootstrap"
    )


def test_oidc_subject_contains_names_and_immutable_ids(repo: RepoPaths) -> None:
    platform = _platform(repo)
    github = platform.github

    assert naming.oidc_subject(platform, "bootstrap") == (
        f"repo:{github.owner}@{github.owner_id}/"
        f"{github.repository}@{github.repository_id}:environment:bootstrap"
    )


def test_management_group_ids(repo: RepoPaths) -> None:
    assert naming.management_group_ids(_platform(repo)) == {"root": "alz", "canary": "alz-canary"}
    assert naming.management_group_resource_id("alz") == (
        "/providers/Microsoft.Management/managementGroups/alz"
    )
    assert naming.state_container("bootstrap") == "tfstate-bootstrap"


@pytest.mark.req("FR-GOV-01", "FR-GOV-03")
def test_both_hierarchies_have_the_same_shape(repo: RepoPaths) -> None:
    """検証用の階層が、本番の階層と同じ構成であること。"""
    platform = _platform(repo)
    hierarchies = naming.hierarchies(platform, config.load_hierarchy(repo.config))
    root, canary = hierarchies["root"], hierarchies["canary"]

    assert root["top_id"] == "alz" and canary["top_id"] == "alz-canary"
    assert root["architecture_name"] == "alz-hierarchy"
    assert canary["architecture_name"] == "alz-canary-hierarchy"
    assert list(root["groups"]) == list(canary["groups"])

    corp, canary_corp = root["groups"]["corp"], canary["groups"]["corp"]
    assert corp["id"] == "alz-corp" and corp["parent_id"] == "alz-landingzones"
    assert corp["resource_id"] == "/providers/Microsoft.Management/managementGroups/alz-corp"
    assert canary_corp["id"] == "alz-canary-corp"
    assert canary_corp["parent_id"] == "alz-canary-landingzones"
    assert canary_corp["display_name"] == corp["display_name"] + " (canary)"
    assert root["groups"]["platform"]["parent_id"] == "alz"
    assert {name: group["level"] for name, group in root["groups"].items()} == {
        name: group["level"] for name, group in canary["groups"].items()
    }


@pytest.mark.req("FR-GOV-03")
def test_subscriptions_are_placed_only_in_the_real_hierarchy(repo: RepoPaths) -> None:
    platform = _platform(repo)
    hierarchies = naming.hierarchies(platform, config.load_hierarchy(repo.config))

    placed = {
        key: subscription_id
        for group in hierarchies["root"]["groups"].values()
        for key, subscription_id in group["subscriptions"].items()
    }
    assert placed == dict(platform.subscriptions)
    assert all(not group["subscriptions"] for group in hierarchies["canary"]["groups"].values())


def test_management_group_ids_stay_within_the_azure_limit(repo: RepoPaths) -> None:
    """管理グループ ID は 90 文字まで。root_id と名前が最長でも収まること。"""
    longest = naming.child_management_group_id("a" * 10 + "-canary", "b" * 31)
    assert len(longest) <= 90


def test_platform_resources_are_named_by_convention(repo: RepoPaths) -> None:
    platform = _platform(repo)
    resources = naming.platform_resources(platform)
    management = f"/subscriptions/{platform.subscriptions['management']}"
    connectivity = f"/subscriptions/{platform.subscriptions['connectivity']}"

    assert resources["log_analytics_workspace_id"] == (
        f"{management}/resourceGroups/rg-alz-logs-jpe"
        "/providers/Microsoft.OperationalInsights/workspaces/law-alz-jpe"
    )
    assert resources["monitor_agent_identity_name"] == "id-alz-ama-jpe"
    assert set(resources["data_collection_rule_ids"]) == {
        "vminsights",
        "changetracking",
        "defendersql",
    }
    assert resources["dns_resource_group_id"] == f"{connectivity}/resourceGroups/rg-alz-dns-jpe"
    assert resources["ddos_protection_plan_id"].endswith(
        "/resourceGroups/rg-alz-network-jpe/providers/Microsoft.Network"
        "/ddosProtectionPlans/ddos-alz-jpe"
    )


@pytest.mark.req("FR-NET-02")
def test_network_resources_are_named_by_convention(repo: RepoPaths) -> None:
    """ネットワークの管理、アドレスのプール、スポークのグループの名前と範囲。"""
    platform = _platform(repo)
    resources = naming.platform_resources(platform)
    manager = resources["network_manager_id"]

    assert manager.endswith(
        "/resourceGroups/rg-alz-network-jpe/providers/Microsoft.Network/networkManagers/avnm-alz"
    )
    assert resources["ipam_root_pool_id"] == f"{manager}/ipamPools/ipam-alz"
    assert set(resources["network_regions"]) == set(platform.regions)

    east = resources["network_regions"]["japaneast"]
    assert east["hub_virtual_network_id"].endswith(
        "/resourceGroups/rg-alz-network-jpe/providers/Microsoft.Network"
        "/virtualNetworks/vnet-alz-hub-jpe"
    )
    # リージョンの範囲の先頭の 16 分の 1 が基盤用、後ろ半分が払い出し用。
    assert east["ipam_pools"] == {
        "region": {"id": f"{manager}/ipamPools/ipam-alz-jpe", "address_prefix": "10.10.0.0/16"},
        "platform": {
            "id": f"{manager}/ipamPools/ipam-alz-jpe-platform",
            "address_prefix": "10.10.0.0/20",
        },
        "landingzones": {
            "id": f"{manager}/ipamPools/ipam-alz-jpe-landingzones",
            "address_prefix": "10.10.128.0/17",
        },
    }
    assert east["network_group_ids"] == {
        "corp": f"{manager}/networkGroups/ng-alz-corp-jpe",
        "online": f"{manager}/networkGroups/ng-alz-online-jpe",
    }
    # もう一方のリージョンのプールも、主リージョンにあるネットワークの管理の下に置く。
    west = resources["network_regions"]["japanwest"]
    assert west["resource_group_id"].endswith("/resourceGroups/rg-alz-network-jpw")
    assert west["ipam_pools"]["region"]["id"] == f"{manager}/ipamPools/ipam-alz-jpw"
