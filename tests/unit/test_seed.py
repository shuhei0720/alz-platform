from __future__ import annotations

import json
from pathlib import Path

import pytest

from alzkit import config, naming, roles, seed
from alzkit.arm import ArmWriter
from alzkit.paths import RepoPaths


@pytest.fixture
def platform(repo: RepoPaths) -> config.Platform:
    return config.load(repo.config, repo.schemas)


def _assignments(fake_arm, identity_suffix: str) -> list[dict]:
    principal_id = fake_arm.find(identity_suffix)["properties"]["principalId"]
    return [
        resource["properties"]
        | {"scope": key.split("/providers/microsoft.authorization/roleassignments/")[0]}
        for key, resource in fake_arm.resources.items()
        if "/roleassignments/" in key and resource["properties"]["principalId"] == principal_id
    ]


@pytest.mark.req("FR-IAM-06")
def test_plan_reads_only_and_lists_everything_to_create(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    result = seed.run(platform, arm_writer, apply=False)

    assert fake_arm.writes == []
    assert fake_arm.resources == {}
    actions = {change.action for change in result.changes}
    assert actions == {seed.CREATE, seed.UPDATE, seed.PENDING}
    assert len(result.pending) == len(result.changes)
    # ID がまだないので、ロール割り当ては中身を決められない。
    pending = [change for change in result.changes if change.action == seed.PENDING]
    assert len(pending) == len(seed.role_assignments(platform))


@pytest.mark.req("FR-IAM-06")
def test_apply_is_idempotent(platform: config.Platform, arm_writer: ArmWriter, fake_arm) -> None:
    first = seed.run(platform, arm_writer, apply=True)
    assert len(first.pending) == len(first.changes)
    assert set(first.client_ids) == {"plan", "bootstrap"}

    writes_after_first = len(fake_arm.writes)
    second = seed.run(platform, arm_writer, apply=True)

    assert second.pending == []
    assert len(fake_arm.writes) == writes_after_first
    assert second.client_ids == first.client_ids


def test_apply_repairs_a_setting_changed_by_hand(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    seed.run(platform, arm_writer, apply=True)
    account = fake_arm.find(naming.control_plane(platform).state_storage_account_name)
    account["properties"]["allowSharedKeyAccess"] = True

    planned = seed.run(platform, arm_writer, apply=False)
    assert [change.action for change in planned.pending] == [seed.UPDATE]
    assert planned.pending[0].differences == ("properties.allowSharedKeyAccess: True → False",)
    assert account["properties"]["allowSharedKeyAccess"] is True

    seed.run(platform, arm_writer, apply=True)
    account = fake_arm.find(naming.control_plane(platform).state_storage_account_name)
    assert account["properties"]["allowSharedKeyAccess"] is False


@pytest.mark.req("NFR-SEC-04", "NFR-OPS-05")
def test_state_storage_accepts_only_entra_id_and_keeps_history(platform: config.Platform) -> None:
    properties = seed.storage_account(platform).body["properties"]
    assert properties["allowSharedKeyAccess"] is False
    assert properties["allowBlobPublicAccess"] is False
    assert properties["minimumTlsVersion"] == "TLS1_2"
    assert properties["supportsHttpsTrafficOnly"] is True

    protection = seed.blob_service(platform).body["properties"]
    assert protection["isVersioningEnabled"] is True
    assert protection["deleteRetentionPolicy"] == {"enabled": True, "days": 30}
    assert protection["containerDeleteRetentionPolicy"] == {"enabled": True, "days": 30}


@pytest.mark.req("NFR-OPS-05")
def test_state_storage_is_protected_from_deletion_by_policy(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    seed.run(platform, arm_writer, apply=True)
    control = naming.control_plane(platform)

    definition = fake_arm.find("/policyDefinitions/alz-deny-storage-delete")["properties"]
    rule = definition["policyRule"]
    assert definition["mode"] == "Indexed"
    assert {"field": "type", "equals": "Microsoft.Storage/storageAccounts"} in rule["if"]["allOf"]
    assert rule["then"] == {
        "effect": "denyAction",
        # リソースグループごと消す操作も拒否する。
        "details": {"actionNames": ["delete"], "cascadeBehaviors": {"resourceGroup": "deny"}},
    }

    assignment_id = naming.state_protection_assignment_id(platform)
    assert assignment_id.lower().startswith(f"{control.resource_group_id.lower()}/providers/")
    assignment = fake_arm.resources[assignment_id.lower()]["properties"]
    assert assignment["policyDefinitionId"] == naming.state_protection_definition_id(platform)
    assert assignment["enforcementMode"] == "Default"
    assert assignment["parameters"] == {
        "storageAccountName": {"value": control.state_storage_account_name}
    }


@pytest.mark.req("NFR-OPS-05")
def test_delete_lock_from_an_earlier_seed_is_removed_after_the_policy_is_in_place(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    """ロックは、アカウントの下のロール割り当てやコンテナーの削除も止めてしまう。"""
    seed.run(platform, arm_writer, apply=True)
    lock = seed.retired_delete_lock(platform)
    arm_writer.put(lock, seed.LOCK_API, {"properties": {"level": "CanNotDelete"}})

    planned = seed.run(platform, arm_writer, apply=False)
    assert [(change.action, change.path) for change in planned.pending] == [(seed.DELETE, lock)]
    assert lock.lower() in fake_arm.resources

    writes_before = len(fake_arm.writes)
    seed.run(platform, arm_writer, apply=True)
    assert lock.lower() not in fake_arm.resources
    assert [request.method for request in fake_arm.writes[writes_before:]] == ["DELETE"]
    assert seed.run(platform, arm_writer, apply=True).pending == []


def test_protection_is_created_before_the_lock_is_removed(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    control = naming.control_plane(platform)
    arm_writer.put(seed.retired_delete_lock(platform), seed.LOCK_API, {"properties": {}})

    seed.run(platform, arm_writer, apply=True)

    writes = [(request.method, request.url.path.lower()) for request in fake_arm.writes]
    assigned = writes.index(("PUT", naming.state_protection_assignment_id(platform).lower()))
    unlocked = writes.index(("DELETE", seed.retired_delete_lock(platform).lower()))
    created = writes.index(("PUT", control.state_storage_account_id.lower()))
    assert created < assigned < unlocked


@pytest.mark.req("FR-IAM-01", "FR-IAM-05")
def test_identities_trust_only_their_own_github_environment(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    seed.run(platform, arm_writer, apply=True)

    for name in seed.IDENTITIES:
        credential = fake_arm.find(f"id-alz-cicd-{name}/federatedIdentityCredentials/github")
        assert credential["properties"] == {
            "issuer": "https://token.actions.githubusercontent.com",
            "subject": naming.oidc_subject(platform, name),
            "audiences": ["api://AzureADTokenExchange"],
        }


@pytest.mark.req("FR-IAM-02")
def test_plan_identity_can_only_read(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    seed.run(platform, arm_writer, apply=True)
    control = naming.control_plane(platform)

    granted = {
        (assignment["scope"], assignment["roleDefinitionId"].rsplit("/", 1)[-1])
        for assignment in _assignments(fake_arm, "id-alz-cicd-plan")
    }
    assert granted == {
        (seed.tenant_root_id(platform).lower(), roles.READER),
        (control.state_storage_account_id.lower(), roles.STORAGE_BLOB_DATA_READER),
    }


@pytest.mark.req("FR-IAM-04")
def test_bootstrap_identity_holds_only_the_documented_roles(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    seed.run(platform, arm_writer, apply=True)
    control = naming.control_plane(platform)
    assignments = _assignments(fake_arm, "id-alz-cicd-bootstrap")
    root = "/providers/microsoft.management/managementgroups/alz"
    canary = "/providers/microsoft.management/managementgroups/alz-canary"

    granted = {
        (assignment["scope"], assignment["roleDefinitionId"].rsplit("/", 1)[-1])
        for assignment in assignments
    }
    # 所有者や共同作成者は持たない。条件なしでロールを割り当てられるのは、本番の階層の中だけ。
    assert granted == {
        (control.state_storage_account_id.lower(), roles.STORAGE_BLOB_DATA_CONTRIBUTOR),
        (control.resource_group_id.lower(), roles.MANAGED_IDENTITY_CONTRIBUTOR),
        (root, roles.MANAGEMENT_GROUP_CONTRIBUTOR),
        (canary, roles.MANAGEMENT_GROUP_CONTRIBUTOR),
        (root, roles.USER_ACCESS_ADMINISTRATOR),
        (canary, roles.RBAC_ADMINISTRATOR),
        (f"/subscriptions/{control.subscription_id}", roles.RBAC_ADMINISTRATOR),
    }
    for assignment in assignments:
        if assignment["roleDefinitionId"].endswith(roles.RBAC_ADMINISTRATOR):
            assert assignment["conditionVersion"] == "2.0"
            assert "ServicePrincipal" in assignment["condition"]
            assert "roleAssignments/write" in assignment["condition"]
            assert "roleAssignments/delete" in assignment["condition"]
    # テナント全体には、ロールを割り当てる権限を持たない。
    assert seed.tenant_root_id(platform).lower() not in {a["scope"] for a in assignments}


@pytest.mark.req("FR-GOV-05")
def test_platform_subscriptions_outside_the_hierarchy_are_moved_under_the_root(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    seed.run(platform, arm_writer, apply=True)

    root = "/providers/microsoft.management/managementgroups/alz"
    placed = {item["name"] for item in fake_arm.descendants(root)}
    assert placed == set(platform.subscriptions.values())
    # 常設部分のサブスクリプションは、階層の外に置いたままにする。
    assert platform.control_plane_subscription_id not in placed


def test_platform_subscriptions_already_inside_the_hierarchy_are_left_alone(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    seed.run(platform, arm_writer, apply=True)
    management = platform.subscriptions["management"]
    root = "/providers/Microsoft.Management/managementGroups/alz"

    # パイプラインが配置した後は、子孫の管理グループの下に見える。種まきは動かさない。
    fake_arm.descendants = lambda group: [  # type: ignore[method-assign]
        {"name": value, "type": "Microsoft.Management/managementGroups/subscriptions"}
        for value in platform.subscriptions.values()
    ]
    del fake_arm.resources[f"{root}/subscriptions/{management}".lower()]
    writes = len(fake_arm.writes)

    result = seed.run(platform, arm_writer, apply=True)

    assert result.pending == []
    assert len(fake_arm.writes) == writes


def test_role_assignments_from_earlier_versions_are_removed(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    seed.run(platform, arm_writer, apply=True)
    principal_id = fake_arm.find("id-alz-cicd-bootstrap")["properties"]["principalId"]
    retired = seed.retired_role_assignments(platform)
    for assignment in retired:
        resource = seed.role_assignment(assignment, principal_id)
        arm_writer.put(resource.path, resource.api_version, dict(resource.body))

    plan = seed.run(platform, arm_writer, apply=False)
    assert [change.action for change in plan.pending] == [seed.DELETE] * len(retired)

    seed.run(platform, arm_writer, apply=True)

    granted = {
        (assignment["scope"], assignment["roleDefinitionId"].rsplit("/", 1)[-1])
        for assignment in _assignments(fake_arm, "id-alz-cicd-bootstrap")
    }
    for assignment in retired:
        assert (assignment.scope.lower(), assignment.role) not in granted
    assert seed.run(platform, arm_writer, apply=False).pending == []


def test_anchor_management_groups_sit_directly_under_the_tenant_root(
    platform: config.Platform,
) -> None:
    groups = {group.body["name"]: group for group in seed.management_groups(platform)}

    assert set(groups) == {"alz", "alz-canary"}
    for group in groups.values():
        parent = group.body["properties"]["details"]["parent"]["id"]
        assert parent == f"/providers/Microsoft.Management/managementGroups/{platform.tenant_id}"


def test_role_assignment_names_are_stable_and_distinct(platform: config.Platform) -> None:
    assignments = seed.role_assignments(platform)
    names = [roles.assignment_name(a.scope, a.role, "principal") for a in assignments]

    assert len(set(names)) == len(names)
    assert names == [roles.assignment_name(a.scope, a.role, "principal") for a in assignments]
    assert roles.assignment_name("/A", roles.READER, "p") == roles.assignment_name(
        "/a", roles.READER, "p"
    )


@pytest.mark.parametrize(
    ("desired", "actual", "expected"),
    [
        ({"a": 1}, {"a": 1, "extra": 2}, []),
        ({"a": {"b": True}}, {"a": {"b": False}}, ["a.b: False → True"]),
        ({"a": {"b": True}}, {}, ["a.b: None → True"]),
        ({"id": "/Providers/X/Y"}, {"id": "/providers/x/y"}, []),
        (
            {"roleDefinitionId": "/providers/Microsoft.Authorization/roleDefinitions/ABC"},
            {"roleDefinitionId": "/subscriptions/s/providers/x/roleDefinitions/abc"},
            [],
        ),
        ({"condition": "a  AND\n b"}, {"condition": "a AND b"}, []),
        ({"condition": None}, {}, []),
        ({"condition": None}, {"condition": "x"}, ["condition: 'x' → None"]),
        ({"audiences": ["a"]}, {"audiences": ["a", "b"]}, ["audiences: ['a', 'b'] → ['a']"]),
    ],
)
def test_differences(desired: dict, actual: dict, expected: list[str]) -> None:
    assert list(seed.differences(desired, actual)) == expected


def test_seed_file_is_written_only_when_it_changes(tmp_path: Path) -> None:
    result = seed.Result(client_ids={"plan": "11111111-1111-1111-1111-111111111111"})

    assert seed.write_seed_file(tmp_path, result) is True
    assert seed.write_seed_file(tmp_path, result) is False

    text = (tmp_path / "seed.yaml").read_text(encoding="utf-8")
    assert config.read_yaml(tmp_path / "seed.yaml") == {
        "plan_client_id": "11111111-1111-1111-1111-111111111111"
    }
    assert text.startswith("#")


def test_seed_sends_the_documented_request_shape(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    seed.run(platform, arm_writer, apply=True)

    puts = [request for request in fake_arm.writes if request.method == "PUT"]
    assert all("api-version" in request.url.params for request in puts)
    group = next(request for request in puts if request.url.path.endswith("/managementGroups/alz"))
    assert json.loads(group.content)["properties"]["displayName"] == platform.root_display_name


@pytest.mark.req("FR-GOV-05")
def test_new_subscriptions_default_into_the_hierarchy(platform: config.Platform) -> None:
    properties = seed.hierarchy_settings(platform).body["properties"]

    assert properties["defaultManagementGroup"] == "alz"
    assert properties["requireAuthorizationForGroupCreation"] is True
