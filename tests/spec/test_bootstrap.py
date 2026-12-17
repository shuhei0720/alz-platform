"""常設部分の土台（種まきと bootstrap スタック）の仕様。

state の置き場所、CI 用の ID、その権限が、設計どおりであることを確かめる。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from alzkit import naming, roles, seed
from alzkit.arm import ArmClient
from alzkit.config import Platform, Stack

STORAGE_API = "2023-05-01"
IDENTITY_API = "2023-01-31"
MANAGEMENT_GROUP_API = "2023-04-01"
LOCK_API = "2020-05-01"


def _identity(arm: ArmClient, platform: Platform, name: str) -> dict[str, Any]:
    return arm.get(naming.cicd_identity_id(platform, name), IDENTITY_API)


def _identity_names(stacks: list[Stack]) -> list[str]:
    return sorted({"plan", *(stack.identity for stack in stacks)})


# --- state の置き場所 ---------------------------------------------------------


@pytest.mark.req("NFR-SEC-04")
def test_state_storage_accepts_only_entra_id_over_tls(arm: ArmClient, platform: Platform) -> None:
    account = arm.get(naming.control_plane(platform).state_storage_account_id, STORAGE_API)
    properties = account["properties"]

    assert properties["allowSharedKeyAccess"] is False
    assert properties["allowBlobPublicAccess"] is False
    assert properties["minimumTlsVersion"] == "TLS1_2"
    assert properties["supportsHttpsTrafficOnly"] is True
    assert account["sku"]["name"] == "Standard_GZRS"


@pytest.mark.req("NFR-OPS-05")
def test_state_can_be_recovered_after_overwrite_or_deletion(
    arm: ArmClient, platform: Platform
) -> None:
    control = naming.control_plane(platform)
    service = arm.get(f"{control.state_storage_account_id}/blobServices/default", STORAGE_API)
    properties = service["properties"]

    assert properties["isVersioningEnabled"] is True
    assert properties["deleteRetentionPolicy"]["enabled"] is True
    assert properties["deleteRetentionPolicy"]["days"] >= 30
    assert properties["containerDeleteRetentionPolicy"]["enabled"] is True

    locks = arm.list(
        f"{control.state_storage_account_id}/providers/Microsoft.Authorization/locks", LOCK_API
    )
    assert "CanNotDelete" in {lock["properties"]["level"] for lock in locks}


@pytest.mark.req("NFR-OPS-06")
def test_every_stack_has_its_own_private_state_container(
    arm: ArmClient, platform: Platform, stacks: list[Stack]
) -> None:
    control = naming.control_plane(platform)
    for stack in stacks:
        container = arm.get(
            f"{control.state_storage_account_id}/blobServices/default/containers/"
            f"{naming.state_container(stack.name)}",
            STORAGE_API,
        )
        assert container["properties"]["publicAccess"] == "None", stack.name


# --- CI 用の ID ---------------------------------------------------------------


@pytest.mark.req("FR-IAM-01", "FR-IAM-05")
def test_identities_trust_only_their_own_github_environment(
    arm: ArmClient, platform: Platform, stacks: list[Stack]
) -> None:
    for name in _identity_names(stacks):
        credentials = list(
            arm.list(
                f"{naming.cicd_identity_id(platform, name)}/federatedIdentityCredentials",
                IDENTITY_API,
            )
        )
        # 信頼する相手は 1 つだけ。ほかのリポジトリ、ブランチ、環境からは使えない。
        assert len(credentials) == 1, name
        properties = credentials[0]["properties"]
        assert properties["issuer"] == naming.GITHUB_OIDC_ISSUER
        assert properties["subject"] == naming.oidc_subject(platform, name)
        assert properties["audiences"] == [naming.ENTRA_TOKEN_EXCHANGE_AUDIENCE]


@pytest.mark.req("FR-IAM-04", "FR-IAM-06")
def test_seeded_identities_have_exactly_the_designed_roles(
    arm: ArmClient,
    platform: Platform,
    granted: Callable[[str], list[Any]],
    eventually: Callable[..., Any],
) -> None:
    for name in seed.IDENTITIES:
        principal_id = _identity(arm, platform, name)["properties"]["principalId"]
        expected = {
            (assignment.scope.lower(), assignment.role)
            for assignment in seed.role_assignments(platform)
            if assignment.identity == name
        }

        def check(principal_id: str = principal_id, expected: set = expected) -> None:
            assert {item.key for item in granted(principal_id)} == expected

        eventually(check)


@pytest.mark.req("FR-IAM-02")
def test_plan_identity_cannot_change_anything(
    arm: ArmClient, platform: Platform, granted: Callable[[str], list[Any]]
) -> None:
    principal_id = _identity(arm, platform, "plan")["properties"]["principalId"]

    assert {item.role for item in granted(principal_id)} <= {
        roles.READER,
        roles.STORAGE_BLOB_DATA_READER,
    }


@pytest.mark.req("FR-IAM-03", "NFR-OPS-06")
def test_governance_identity_has_exactly_the_designed_roles(
    arm: ArmClient,
    platform: Platform,
    stacks: list[Stack],
    granted: Callable[[str], list[Any]],
    eventually: Callable[..., Any],
) -> None:
    control = naming.control_plane(platform)
    principal_id = _identity(arm, platform, "governance")["properties"]["principalId"]
    anchors = [
        naming.management_group_resource_id(group_id)
        for group_id in naming.management_group_ids(platform).values()
    ]
    containers = [
        f"{control.state_storage_account_id}/blobServices/default/containers/"
        f"{naming.state_container(stack.name)}"
        for stack in stacks
        if stack.identity == "governance"
    ]
    expected = {
        *((scope.lower(), roles.MANAGEMENT_GROUP_CONTRIBUTOR) for scope in anchors),
        *((scope.lower(), roles.RESOURCE_POLICY_CONTRIBUTOR) for scope in anchors),
        *((scope.lower(), roles.RBAC_ADMINISTRATOR) for scope in anchors),
        *(
            (f"/subscriptions/{subscription_id}", roles.RBAC_ADMINISTRATOR)
            for subscription_id in platform.subscriptions.values()
        ),
        *((scope.lower(), roles.STORAGE_BLOB_DATA_CONTRIBUTOR) for scope in containers),
    }

    def check() -> None:
        assert {item.key for item in granted(principal_id)} == expected

    eventually(check)


@pytest.mark.req("FR-IAM-04")
def test_role_delegation_is_limited_by_condition(
    arm: ArmClient,
    platform: Platform,
    stacks: list[Stack],
    policy_roles: dict[str, str],
    granted: Callable[[str], list[Any]],
) -> None:
    """ロールを割り当てる権限を持つ ID は、割り当て先（とロール）を条件で絞ってあること。"""
    principal_ids = {
        name: _identity(arm, platform, name)["properties"]["principalId"]
        for name in _identity_names(stacks)
    }

    for name, principal_id in principal_ids.items():
        for item in granted(principal_id):
            # 所有者に相当するロールは、どの CI 用の ID にも与えない。
            assert item.role not in {roles.OWNER, roles.USER_ACCESS_ADMINISTRATOR}, name
            if item.role != roles.RBAC_ADMINISTRATOR:
                continue
            assert item.condition, f"{name}: {item.scope} の割り当てに条件がない"
            assert "'ServicePrincipal'" in item.condition
            if name == "governance":
                # ロールは一覧にあるものだけ。CI 用の ID には割り当てられない。
                for role_id in policy_roles:
                    assert role_id in item.condition, f"{policy_roles[role_id]} が条件にない"
                for other in principal_ids.values():
                    assert other in item.condition
                assert "GuidNotEquals" in item.condition


# --- 基盤の置き場所 -----------------------------------------------------------


@pytest.mark.req("FR-IAM-04")
def test_anchor_management_groups_sit_under_the_tenant_root(
    arm: ArmClient, platform: Platform
) -> None:
    for group_id in naming.management_group_ids(platform).values():
        group = arm.get(naming.management_group_resource_id(group_id), MANAGEMENT_GROUP_API)
        parent = group["properties"]["details"]["parent"]["id"]
        assert parent.lower() == seed.tenant_root_id(platform).lower(), group_id


@pytest.mark.req("FR-GOV-05")
def test_new_subscriptions_land_inside_the_hierarchy(arm: ArmClient, platform: Platform) -> None:
    """管理グループを指定せずに作ったサブスクリプションが、階層の外（テナント直下）に置かれないこと。"""
    settings = arm.get(f"{seed.tenant_root_id(platform)}/settings/default", MANAGEMENT_GROUP_API)
    properties = settings["properties"]
    root = naming.management_group_ids(platform)["root"]

    assert properties["defaultManagementGroup"] == root
    # 権限のない人が、階層の外に管理グループを作れないこと。
    assert properties["requireAuthorizationForGroupCreation"] is True
