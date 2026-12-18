"""ロール割り当てが、決めた範囲に収まっていること。"""

from __future__ import annotations

import pytest

from alzkit import plan

# CI 用の ID にロールを与えるスタック。
CICD_STACKS = {"bootstrap"}
# ポリシーのマネージド ID にロールを与えるスタック。
POLICY_STACKS = {"policy", "policy-canary"}


def _lines(found: list[plan.PlannedRoleAssignment]) -> str:
    return "\n".join(f"  {item.address} (role: {item.role})" for item in found)


@pytest.mark.req("FR-IAM-04")
def test_cicd_identities_do_not_get_owner_like_roles(
    changes: list[plan.Change], stack: str | None
) -> None:
    """CI 用の ID に、所有者とユーザーアクセス管理者を与えないこと。"""
    if stack not in CICD_STACKS:
        pytest.skip("CI 用の ID にロールを与えるスタックだけが対象")
    found = plan.owner_like(plan.role_assignments(changes))

    assert not found, "CI 用の ID に、所有者に相当するロールを与えようとしています:\n" + _lines(
        found
    )


@pytest.mark.req("FR-IAM-04")
def test_role_delegation_is_always_conditional(
    changes: list[plan.Change], stack: str | None
) -> None:
    """ロールを割り当てる権限は、必ず条件（割り当て先とロールの制限）つきで与えること。"""
    if stack not in CICD_STACKS:
        pytest.skip("CI 用の ID にロールを与えるスタックだけが対象")
    found = plan.unconditional_delegations(plan.role_assignments(changes))

    assert not found, "条件のない、ロールを割り当てる権限があります:\n" + _lines(found)


@pytest.mark.req("FR-IAM-04")
def test_created_roles_list_their_actions_one_by_one(
    changes: list[plan.Change], stack: str | None
) -> None:
    """作るロールが、ワイルドカードと権限の管理を含まないこと。"""
    if stack not in CICD_STACKS:
        pytest.skip("CI 用の ID にロールを与えるスタックだけが対象")
    found = plan.broad_role_definitions(changes)

    assert not found, (
        "操作を 1 つずつ列挙していないロール、または権限の管理を含むロールを作ろうとしています:\n"
        + "\n".join(f"  {address}" for address in found)
    )


@pytest.mark.req("FR-IAM-04")
def test_policy_identities_get_only_allowed_roles(
    changes: list[plan.Change], stack: str | None, policy_roles: dict[str, str]
) -> None:
    """ポリシーのマネージド ID に割り当てるロールが、config/policy-roles.yaml にあること。"""
    if stack not in POLICY_STACKS:
        pytest.skip("ポリシーのスタックだけが対象")
    found = plan.outside_allowlist(plan.role_assignments(changes), set(policy_roles))

    assert not found, (
        "config/policy-roles.yaml にないロールが必要です。必要性を確かめて 1 行足す PR を先に出し、"
        "bootstrap を適用してください（governance の ID は、一覧にないロールを割り当てられない）:\n"
        + _lines(found)
    )


@pytest.mark.req("FR-IAM-04")
def test_policy_roles_go_only_to_service_principals(
    changes: list[plan.Change], stack: str | None
) -> None:
    """ポリシーのスタックのロール割り当てが、割り当て先の種類（ServicePrincipal）を明記していること。"""
    if stack not in POLICY_STACKS:
        pytest.skip("ポリシーのスタックだけが対象")
    found = plan.not_to_service_principals(plan.role_assignments(changes))

    assert not found, (
        "割り当て先の種類が ServicePrincipal と書かれていないロール割り当てがあります:\n"
        + _lines(found)
    )
