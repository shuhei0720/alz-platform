from __future__ import annotations

from alzkit import config, naming
from alzkit.paths import RepoPaths


def _platform(repo: RepoPaths) -> config.Platform:
    return config.load(repo.config, repo.schemas)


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
