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
    assert seed.delete_lock(platform).body["properties"]["level"] == "CanNotDelete"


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
def test_bootstrap_identity_can_assign_roles_only_to_service_principals(
    platform: config.Platform, arm_writer: ArmWriter, fake_arm
) -> None:
    seed.run(platform, arm_writer, apply=True)
    control = naming.control_plane(platform)
    assignments = _assignments(fake_arm, "id-alz-cicd-bootstrap")

    by_role: dict[str, list[dict]] = {}
    for assignment in assignments:
        by_role.setdefault(assignment["roleDefinitionId"].rsplit("/", 1)[-1], []).append(assignment)

    # 所有者や共同作成者のような広いロールは持たない。
    assert set(by_role) == {
        roles.RBAC_ADMINISTRATOR,
        roles.MANAGED_IDENTITY_CONTRIBUTOR,
        roles.STORAGE_BLOB_DATA_CONTRIBUTOR,
    }
    delegated = by_role[roles.RBAC_ADMINISTRATOR]
    assert {assignment["scope"] for assignment in delegated} == {
        "/providers/microsoft.management/managementgroups/alz",
        "/providers/microsoft.management/managementgroups/alz-canary",
        *(f"/subscriptions/{value}" for value in platform.subscriptions.values()),
        f"/subscriptions/{control.subscription_id}",
    }
    for assignment in delegated:
        assert assignment["conditionVersion"] == "2.0"
        assert "ServicePrincipal" in assignment["condition"]
        assert "roleAssignments/write" in assignment["condition"]
        assert "roleAssignments/delete" in assignment["condition"]
    # テナント全体には、ロールを割り当てる権限を持たない。
    assert seed.tenant_root_id(platform).lower() not in {a["scope"] for a in assignments}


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
