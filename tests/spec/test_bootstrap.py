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

BUDGET_API = "2026-06-01"
STORAGE_API = "2026-09-01"
IDENTITY_API = "2024-11-30"
MANAGEMENT_GROUP_API = "2023-04-01"
LOCK_API = "2020-05-01"
POLICY_EXEMPTION_API = "2022-07-01-preview"
ROLE_DEFINITION_API = "2022-04-01"


def _identity(arm: ArmClient, platform: Platform, name: str) -> dict[str, Any]:
    return arm.get(naming.cicd_identity_id(platform, name), IDENTITY_API)


def _log_destination_role(arm: ArmClient, platform: Platform) -> dict[str, Any]:
    """診断設定の送り先に、運用ログのワークスペースを指定するためのロール。ログは読めないこと。"""
    root = naming.management_group_resource_id(naming.management_group_ids(platform)["root"])
    (role,) = arm.list(
        f"{root}/providers/Microsoft.Authorization/roleDefinitions",
        ROLE_DEFINITION_API,
        **{"$filter": f"roleName eq '{platform.root_id}-log-destination'"},
    )
    assert role["properties"]["assignableScopes"] == [root]
    assert role["properties"]["permissions"] == [
        {
            "actions": [
                "Microsoft.OperationalInsights/workspaces/read",
                "Microsoft.OperationalInsights/workspaces/sharedKeys/action",
            ],
            "notActions": [],
            "dataActions": [],
            "notDataActions": [],
        }
    ]
    return role


def _flow_log_destination_role(arm: ArmClient, platform: Platform) -> dict[str, Any]:
    """VNet のフローログの書き込み先に、ストレージを指定するためのロール（ADR-0041）。

    Traffic Analytics が有効なときだけ、データ収集ルールとエンドポイントを作れる。
    ストレージのデータには触れない（データの操作がなく、ストレージは共有キーを禁止している）。
    """
    root = naming.management_group_resource_id(naming.management_group_ids(platform)["root"])
    (role,) = arm.list(
        f"{root}/providers/Microsoft.Authorization/roleDefinitions",
        ROLE_DEFINITION_API,
        **{"$filter": f"roleName eq '{platform.root_id}-flow-log-destination'"},
    )
    analytics = [
        f"Microsoft.Insights/{kind}/{operation}"
        for kind in ("dataCollectionEndpoints", "dataCollectionRules")
        for operation in ("delete", "read", "write")
    ]
    assert role["properties"]["assignableScopes"] == [root]
    assert role["properties"]["permissions"] == [
        {
            "actions": [
                "Microsoft.Storage/storageAccounts/listAccountSas/action",
                "Microsoft.Storage/storageAccounts/listKeys/action",
                "Microsoft.Storage/storageAccounts/listServiceSas/action",
                "Microsoft.Storage/storageAccounts/read",
                *(analytics if platform.toggles["traffic_analytics"] else []),
            ],
            "notActions": [],
            "dataActions": [],
            "notDataActions": [],
        }
    ]
    return role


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
    assert properties["containerDeleteRetentionPolicy"]["days"] >= 30


@pytest.mark.req("NFR-OPS-05")
def test_state_storage_cannot_be_deleted(arm: ArmClient, platform: Platform) -> None:
    control = naming.control_plane(platform)
    assignment = arm.get(
        naming.state_protection_assignment_id(platform), seed.POLICY_ASSIGNMENT_API
    )["properties"]
    assert assignment["enforcementMode"] == "Default"
    assert assignment["parameters"]["storageAccountName"]["value"] == (
        control.state_storage_account_name
    )

    definition = arm.get(assignment["policyDefinitionId"], seed.POLICY_DEFINITION_API)["properties"]
    assert definition["mode"] == "Indexed"
    conditions = definition["policyRule"]["if"]["allOf"]
    assert {"field": "type", "equals": "Microsoft.Storage/storageAccounts"} in conditions
    assert {"field": "name", "equals": "[parameters('storageAccountName')]"} in conditions
    then = definition["policyRule"]["then"]
    assert then["effect"].lower() == "denyaction"
    assert then["details"]["actionNames"] == ["delete"]
    # リソースグループごと消す操作も拒否する。
    assert then["details"]["cascadeBehaviors"] == {"resourceGroup": "deny"}

    # 免除で、守りを外されていない。
    exemptions = arm.list(
        f"{control.resource_group_id}/providers/Microsoft.Authorization/policyExemptions",
        POLICY_EXEMPTION_API,
    )
    protection = naming.state_protection_assignment_id(platform).lower()
    assert [
        exemption["id"]
        for exemption in exemptions
        if exemption["properties"]["policyAssignmentId"].lower() == protection
    ] == []


@pytest.mark.req("NFR-OPS-06")
def test_nothing_locks_the_state_storage(arm: ArmClient, platform: Platform) -> None:
    """ロックは、アカウントの下のコンテナーやロール割り当ての削除も止める。

    スタックや ID を減らす変更を、パイプラインが apply できなくなる。
    削除から守るのは、ポリシーで行う。
    """
    control = naming.control_plane(platform)
    subscription = f"/subscriptions/{control.subscription_id}"
    resource_group = control.resource_group_id.lower()

    def reaches_the_state_storage(lock_id: str) -> bool:
        scope = lock_id.lower().split("/providers/microsoft.authorization/locks/")[0]
        return scope in (subscription, resource_group) or scope.startswith(f"{resource_group}/")

    # サブスクリプションの中のロックが、どの階層のものもすべて返る。
    locks = arm.list(f"{subscription}/providers/Microsoft.Authorization/locks", LOCK_API)
    assert [lock["id"] for lock in locks if reaches_the_state_storage(lock["id"])] == []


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


@pytest.mark.req("FR-IAM-01", "FR-IAM-05", "NFR-SEC-06")
def test_identities_trust_only_their_own_github_environment(
    arm: ArmClient, platform: Platform, stacks: list[Stack]
) -> None:
    """変更用の ID は、main の内容で動く apply のジョブだけを信頼すること。

    式で書いた信頼は、安定版の API では見えない。プレビュー版で、すべてを数える。
    """
    for name in _identity_names(stacks):
        credentials = list(
            arm.list(
                f"{naming.cicd_identity_id(platform, name)}/federatedIdentityCredentials",
                seed.FEDERATED_CREDENTIAL_API,
            )
        )
        # 信頼する相手は 1 つだけ。ほかのリポジトリ、環境からは使えない。
        # ポータルの ID だけは、main のエージェントの評価も信頼する（ADR-0034）。
        if name == naming.EVALUATION_IDENTITY:
            evaluation = next(item for item in credentials if item["name"] == "github-agents")
            assert evaluation["properties"]["claimsMatchingExpression"] == {
                "languageVersion": 1,
                "value": naming.oidc_main_only(platform, name, naming.EVALUATION_WORKFLOW),
            }
            credentials = [item for item in credentials if item is not evaluation]
        assert len(credentials) == 1, name
        properties = credentials[0]["properties"]
        assert properties["issuer"] == naming.GITHUB_OIDC_ISSUER
        assert properties["audiences"] == [naming.ENTRA_TOKEN_EXCHANGE_AUDIENCE]
        if name == naming.READ_ONLY_IDENTITY:
            # 読み取りだけの ID は、PR からも使う。
            assert properties["subject"] == naming.oidc_subject(platform, name)
            assert not properties.get("claimsMatchingExpression")
        else:
            # ブランチに置いたコードやワークフローからは、使えない。
            assert not properties.get("subject"), name
            assert properties["claimsMatchingExpression"] == {
                "languageVersion": 1,
                "value": naming.oidc_main_only(platform, name),
            }, name


def _created_group_ownership(hierarchies: dict[str, dict[str, Any]]) -> set[tuple[str, str]]:
    """bootstrap の ID が作る管理グループの、所有者ロール。

    管理グループを作った ID は、Azure の仕様でその管理グループの所有者になる。
    基盤がデプロイされている間だけ存在し、基盤を削除すると管理グループと一緒に消える。
    """
    return {
        (group["resource_id"].lower(), roles.OWNER)
        for hierarchy in hierarchies.values()
        for group in hierarchy["groups"].values()
    }


@pytest.mark.req("FR-IAM-04", "FR-IAM-06")
def test_seeded_identities_have_exactly_the_designed_roles(
    arm: ArmClient,
    platform: Platform,
    hierarchies: dict[str, dict[str, Any]],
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
        # 種まきが与えたもの以外に持ってよいのは、bootstrap は自分で作った管理グループの所有者だけ。
        # directory は、bootstrap スタックが与えるもの（下の test_directory_identity_...）だけ。
        tolerated = {
            "bootstrap": _created_group_ownership(hierarchies),
            "directory": _directory_roles(platform),
        }.get(name, set())

        def check(
            principal_id: str = principal_id, expected: set = expected, tolerated: set = tolerated
        ) -> None:
            actual = {item.key for item in granted(principal_id)}
            assert expected <= actual
            assert actual - expected <= tolerated

        eventually(check)


def _directory_roles(platform: Platform) -> set[tuple[str, str]]:
    """directory（チームとアプリの登録）が Azure で持つロール。

    読むのは、グループの所有者にする 2 つの ID と、自分の state だけ。
    """
    control = naming.control_plane(platform)
    return {
        (naming.cicd_identity_id(platform, "directory").lower(), roles.READER),
        (naming.portal(platform).identity_id.lower(), roles.READER),
        (
            f"{control.state_storage_account_id}/blobServices/default/containers/"
            f"{naming.state_container('entra')}".lower(),
            roles.STORAGE_BLOB_DATA_CONTRIBUTOR,
        ),
    }


@pytest.mark.req("FR-IAM-03", "FR-IAM-09")
def test_directory_identity_has_exactly_the_designed_roles(
    arm: ArmClient,
    platform: Platform,
    granted: Callable[[str], list[Any]],
    eventually: Callable[..., Any],
) -> None:
    principal_id = _identity(arm, platform, "directory")["properties"]["principalId"]

    def check() -> None:
        assert {item.key for item in granted(principal_id)} == _directory_roles(platform)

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
    # ポリシーの定義と割り当て、その修復用の ID へのロール割り当て（条件つき）だけ。
    # 管理グループを作る権限と、サブスクリプションを動かす権限は持たない。
    expected = {
        *((scope.lower(), roles.RESOURCE_POLICY_CONTRIBUTOR) for scope in anchors),
        *((scope.lower(), roles.RBAC_ADMINISTRATOR) for scope in anchors),
        *((scope.lower(), roles.STORAGE_BLOB_DATA_CONTRIBUTOR) for scope in containers),
    }

    def check() -> None:
        assert {item.key for item in granted(principal_id)} == expected

    eventually(check)


@pytest.mark.req("FR-IAM-03", "NFR-OPS-06")
def test_management_identity_has_exactly_the_designed_roles(
    arm: ArmClient,
    platform: Platform,
    stacks: list[Stack],
    granted: Callable[[str], list[Any]],
    eventually: Callable[..., Any],
) -> None:
    control = naming.control_plane(platform)
    principal_id = _identity(arm, platform, "management")["properties"]["principalId"]
    containers = [
        f"{control.state_storage_account_id}/blobServices/default/containers/"
        f"{naming.state_container(stack.name)}"
        for stack in stacks
        if stack.identity == "management"
    ]
    # 管理用とセキュリティ用のサブスクリプションにリソースを作る。ロールの割り当てはできない。
    # 残りの基盤用サブスクリプションでは、予算だけを扱える。
    # 本番の階層では、監視の設定（管理グループの操作ログを送る診断設定）だけを扱える。
    resource_subscriptions = ("management", "security")
    top = naming.management_group_resource_id(naming.management_group_ids(platform)["root"])
    expected = {
        (top.lower(), roles.MONITORING_CONTRIBUTOR),
        *(
            (
                f"/subscriptions/{subscription_id}".lower(),
                roles.CONTRIBUTOR
                if name in resource_subscriptions
                else roles.COST_MANAGEMENT_CONTRIBUTOR,
            )
            for name, subscription_id in platform.subscriptions.items()
        ),
        *((scope.lower(), roles.STORAGE_BLOB_DATA_CONTRIBUTOR) for scope in containers),
    }

    def check() -> None:
        assert {item.key for item in granted(principal_id)} == expected

    eventually(check)


@pytest.mark.req("FR-IAM-03", "NFR-OPS-06")
def test_connectivity_identity_has_exactly_the_designed_roles(
    arm: ArmClient,
    platform: Platform,
    stacks: list[Stack],
    granted: Callable[[str], list[Any]],
    eventually: Callable[..., Any],
) -> None:
    control = naming.control_plane(platform)
    principal_id = _identity(arm, platform, "connectivity")["properties"]["principalId"]
    containers = [
        f"{control.state_storage_account_id}/blobServices/default/containers/"
        f"{naming.state_container(stack.name)}"
        for stack in stacks
        if stack.identity == "connectivity"
    ]
    root = naming.management_group_resource_id(naming.management_group_ids(platform)["root"])
    (scope_role,) = arm.list(
        f"{root}/providers/Microsoft.Authorization/roleDefinitions",
        ROLE_DEFINITION_API,
        **{"$filter": f"roleName eq '{platform.root_id}-network-manager-scope'"},
    )
    # ネットワークの管理（AVNM）の範囲に管理グループを指定するための、操作が 1 つだけのロール。
    assert scope_role["properties"]["assignableScopes"] == [root]
    assert scope_role["properties"]["permissions"] == [
        {
            "actions": ["Microsoft.Network/virtualNetworks/write"],
            "notActions": [],
            "dataActions": [],
            "notDataActions": [],
        }
    ]
    log_role = _log_destination_role(arm, platform)
    flow_log_role = _flow_log_destination_role(arm, platform)
    management = f"/subscriptions/{platform.subscriptions['management']}".lower()
    connectivity = f"/subscriptions/{platform.subscriptions['connectivity']}".lower()
    # 接続用サブスクリプションにリソースを作る。ロールの割り当ては、カスタムの Private DNS
    # ゾーンの置き場所で、vending に権限を渡すときだけ
    # （条件は test_role_delegation_is_limited_by_condition）。
    # vending のオブジェクト ID を読む。
    # 管理用とセキュリティ用のサブスクリプションでは、ワークスペース（運用ログと Sentinel）を
    # ログの送り先に指定できるだけ。管理用では、ハブのフローログの書き込み先も指定できる。
    expected = {
        (connectivity, roles.CONTRIBUTOR),
        (connectivity, roles.RBAC_ADMINISTRATOR),
        (naming.cicd_identity_id(platform, "vending").lower(), roles.READER),
        (root.lower(), scope_role["name"].lower()),
        *(
            (f"/subscriptions/{platform.subscriptions[name]}".lower(), log_role["name"].lower())
            for name in ("management", "security")
        ),
        (management, flow_log_role["name"].lower()),
        *((scope.lower(), roles.STORAGE_BLOB_DATA_CONTRIBUTOR) for scope in containers),
    }

    def check() -> None:
        assert {item.key for item in granted(principal_id)} == expected

    eventually(check)


def _purchasing(stacks: list[Stack]) -> str:
    return next(stack.identity for stack in stacks if stack.name == "purchases")


@pytest.mark.req("FR-IAM-03", "FR-VND-02", "FR-GOV-04", "FR-VND-09")
def test_vending_identity_has_exactly_the_designed_roles(
    arm: ArmClient,
    platform: Platform,
    stacks: list[Stack],
    granted: Callable[[str], list[Any]],
    eventually: Callable[..., Any],
) -> None:
    control = naming.control_plane(platform)
    portal = naming.portal(platform)
    principal_id = _identity(arm, platform, "vending")["properties"]["principalId"]
    containers = [
        f"{control.state_storage_account_id}/blobServices/default/containers/"
        f"{naming.state_container(stack.name)}"
        for stack in stacks
        if stack.identity == "vending"
    ]
    root = naming.management_group_resource_id(naming.management_group_ids(platform)["root"])
    (network_role,) = arm.list(
        f"{root}/providers/Microsoft.Authorization/roleDefinitions",
        ROLE_DEFINITION_API,
        **{"$filter": f"roleName eq '{platform.root_id}-vending-network'"},
    )
    # 払い出した VNet を、共有のリソースに結び付ける操作だけのロール。
    # アドレスのプール、ネットワークグループ、Private DNS ゾーンと DNS の転送ルールセットのリンク、
    # ファイアウォールの払い出しごとのルール（ルールのまとまりと IP グループ）、GatewaySubnet の
    # 経路表の経路のほかには、何も触れない。
    # ファイアウォール、そのポリシー、経路表、転送ルールセットそのものは、読むだけ。
    # DDoS 保護プランは、ポリシーが VNet に付けるので、参加するだけ。
    # ハブの VNet のピアリングは、広げた VNet のアドレス空間を同期するために、読み書きする。
    (permissions,) = network_role["properties"]["permissions"]
    assert network_role["properties"]["assignableScopes"] == [root]
    assert permissions["notActions"] == permissions["dataActions"] == []
    assert permissions["actions"]
    for action in permissions["actions"]:
        assert "*" not in action
        assert action.startswith(
            (
                "Microsoft.Network/networkManagers/ipamPools/",
                "Microsoft.Network/networkManagers/networkGroups/",
                "Microsoft.Network/privateDnsZones/virtualNetworkLinks/",
                "Microsoft.Network/dnsForwardingRulesets/virtualNetworkLinks/",
                "Microsoft.Network/firewallPolicies/ruleCollectionGroups/",
                "Microsoft.Network/ipGroups/",
                "Microsoft.Network/routeTables/routes/",
            )
        ) or action in {
            "Microsoft.Network/virtualNetworks/read",
            "Microsoft.Network/firewallPolicies/read",
            "Microsoft.Network/routeTables/read",
            "Microsoft.Network/virtualNetworks/join/action",
            "Microsoft.Network/virtualNetworks/virtualNetworkPeerings/read",
            "Microsoft.Network/virtualNetworks/virtualNetworkPeerings/write",
            "Microsoft.Network/ddosProtectionPlans/join/action",
            "Microsoft.Network/dnsForwardingRulesets/read",
            "Microsoft.Network/locations/dnsResolverOperationResults/read",
            "Microsoft.Network/locations/dnsResolverOperationStatuses/read",
        }, action
    custom_roles = naming.custom_role_ids(platform)
    # カスタムの Private DNS ゾーンを作るロール（置き場所のリソースグループだけで持つ）と、
    # 使う人に渡す、レコードの登録だけのロール。どちらも Private DNS のほかには触れない。
    dns_role = arm.get(
        f"{root}/providers/Microsoft.Authorization/roleDefinitions/{custom_roles['vending_dns']}",
        ROLE_DEFINITION_API,
    )
    records_role = arm.get(
        f"{root}/providers/Microsoft.Authorization/roleDefinitions/{custom_roles['dns_records']}",
        ROLE_DEFINITION_API,
    )
    for role in (dns_role, records_role):
        (permissions,) = role["properties"]["permissions"]
        assert role["properties"]["assignableScopes"] == [root]
        assert permissions["notActions"] == permissions["dataActions"] == []
        for action in permissions["actions"]:
            assert "*" not in action
            assert action.startswith(
                (
                    "Microsoft.Network/privateDns",
                    "Microsoft.Resources/subscriptions/resourceGroups/",
                )
            ), action
    (records,) = records_role["properties"]["permissions"]
    # レコードだけ。ゾーン、SOA、リンクは変えられない。
    assert [
        action
        for action in records["actions"]
        if action.endswith(("/write", "/delete"))
        and action.split("/")[2] not in {"A", "AAAA", "CNAME", "MX", "PTR", "SRV", "TXT"}
    ] == []
    log_role = _log_destination_role(arm, platform)
    flow_log_role = _flow_log_destination_role(arm, platform)
    custom_dns = naming.platform_resources(platform)["custom_dns_resource_group_id"].lower()
    # ポリシーの割り当てを、適用除外の対象に指定するロール。割り当てそのものは変えられない。
    (exemption_role,) = arm.list(
        f"{root}/providers/Microsoft.Authorization/roleDefinitions",
        ROLE_DEFINITION_API,
        **{"$filter": f"roleName eq '{platform.root_id}-policy-exemption'"},
    )
    assert exemption_role["properties"]["assignableScopes"] == [root]
    assert exemption_role["properties"]["permissions"] == [
        {
            "actions": [
                "Microsoft.Authorization/policyAssignments/exempt/action",
                "Microsoft.Authorization/policyAssignments/read",
                "Microsoft.Authorization/policySetDefinitions/read",
            ],
            "notActions": [],
            "dataActions": [],
            "notDataActions": [],
        }
    ]
    # サブスクリプションを本番の階層の管理グループに置く。共有のリソースには、上のロールと、
    # ワークスペースをログの送り先に、ストレージをフローログの書き込み先に指定するロールだけ。
    expected = {
        (root.lower(), roles.MANAGEMENT_GROUP_CONTRIBUTOR),
        (root.lower(), exemption_role["name"].lower()),
        (
            f"/subscriptions/{platform.subscriptions['connectivity']}".lower(),
            network_role["name"].lower(),
        ),
        *(
            (f"/subscriptions/{platform.subscriptions[name]}".lower(), log_role["name"].lower())
            for name in ("management", "security")
        ),
        (
            f"/subscriptions/{platform.subscriptions['management']}".lower(),
            flow_log_role["name"].lower(),
        ),
        # 払い出しごとのエージェントのプロジェクトを作る。モデルは呼べない。
        (portal.foundry_id.lower(), portal.agent_projects_role_id.rsplit("/", 1)[-1]),
        # 予約を買う ID を読む（購入のあるサブスクリプションに、予約の購入者のロールを付けるため）。
        (naming.cicd_identity_id(platform, _purchasing(stacks)).lower(), roles.READER),
        *((scope.lower(), roles.STORAGE_BLOB_DATA_CONTRIBUTOR) for scope in containers),
    }
    # カスタムの Private DNS ゾーンの置き場所で、ゾーンを作り、使う人にレコードの登録を渡す。
    # 与えるのは接続のスタックで、このテストの後に動くので、あってもなくてもよい
    # （あることは、接続のスタックの仕様 test_connectivity.py が確かめる）。
    delegated = {
        (custom_dns, custom_roles["vending_dns"]),
        (custom_dns, roles.RBAC_ADMINISTRATOR),
    }
    reserved = {
        f"/subscriptions/{subscription_id}".lower()
        for subscription_id in (
            *platform.subscriptions.values(),
            platform.control_plane_subscription_id,
        )
    }

    def check() -> None:
        found = {item.key for item in granted(principal_id)}
        assert expected <= found
        # ほかに持つのは、払い出したサブスクリプションの所有者だけ
        # （作成者として得るか、人が割り当てる）。
        # 基盤用と常設部分のサブスクリプションには、持たない。
        for scope, role in found - expected - delegated:
            assert role == roles.OWNER, (scope, role)
            assert scope.count("/") == 2 and scope.startswith("/subscriptions/"), scope
            assert scope not in reserved, scope

    eventually(check)


@pytest.mark.req("FR-IAM-03", "FR-PRT-13")
def test_portal_identities_have_exactly_the_designed_roles(
    arm: ArmClient,
    platform: Platform,
    granted: Callable[[str], list[Any]],
    eventually: Callable[..., Any],
) -> None:
    """ポータルをデプロイする ID と、ポータルが Azure を読むのに使う ID。"""
    control = naming.control_plane(platform)
    portal = naming.portal(platform)
    root = naming.management_group_resource_id(naming.management_group_ids(platform)["root"])
    state = (
        f"{control.state_storage_account_id}/blobServices/default/containers/"
        f"{naming.state_container('portal')}"
    )
    deploy = _identity(arm, platform, "portal")["properties"]["principalId"]
    app = arm.get(portal.identity_id, IDENTITY_API)["properties"]["principalId"]
    # デプロイする ID: アプリと定期通知のジョブと送信の窓口を作り直し、配布物を置き、
    # アプリとジョブにポータルの ID を持たせる。エージェントのモデルを置き、配る前に評価する。
    expected_deploy = {
        (portal.resource_group_id.lower(), roles.CONTAINER_APPS_CONTRIBUTOR),
        (portal.resource_group_id.lower(), roles.CONTAINER_APPS_JOBS_CONTRIBUTOR),
        (portal.resource_group_id.lower(), roles.COMMUNICATION_OWNER),
        (portal.identity_id.lower(), roles.MANAGED_IDENTITY_OPERATOR),
        (portal.releases_container_id.lower(), roles.STORAGE_BLOB_DATA_CONTRIBUTOR),
        (state.lower(), roles.STORAGE_BLOB_DATA_CONTRIBUTOR),
        (portal.foundry_id.lower(), portal.agent_models_role_id.rsplit("/", 1)[-1]),
        (portal.foundry_id.lower(), roles.FOUNDRY_USER),
    }
    # アドレスのプールの使用量を読むロール。操作は 2 つで、どちらも読むだけ。
    (addresses_role,) = arm.list(
        f"{root}/providers/Microsoft.Authorization/roleDefinitions",
        ROLE_DEFINITION_API,
        **{"$filter": f"roleName eq '{platform.root_id}-portal-addresses'"},
    )
    assert addresses_role["properties"]["assignableScopes"] == [root]
    assert addresses_role["properties"]["permissions"] == [
        {
            "actions": [
                "Microsoft.Network/networkManagers/ipamPools/getPoolUsage/action",
                "Microsoft.Network/networkManagers/ipamPools/listAssociatedResources/action",
            ],
            "notActions": [],
            "dataActions": [],
            "notDataActions": [],
        }
    ]
    # ポータルの ID: Azure のリソースを変更するロールを持たない。基盤を読み、自分の配布物を読み、
    # 自分の記録を読み書きし、GitHub App の秘密鍵を取り込んで署名する。定期通知のジョブを起動し、
    # そのメールを送る。エージェントを呼び出す。
    # 常設部分用のサブスクリプションは階層の外にあるので、そこは費用だけを読む。
    expected_app = {
        (root.lower(), roles.READER),
        (
            f"/subscriptions/{platform.subscriptions['connectivity']}".lower(),
            addresses_role["name"].lower(),
        ),
        (f"/subscriptions/{control.subscription_id}".lower(), roles.COST_MANAGEMENT_READER),
        (portal.releases_container_id.lower(), roles.STORAGE_BLOB_DATA_READER),
        (portal.records_table_id.lower(), roles.STORAGE_TABLE_DATA_CONTRIBUTOR),
        (portal.vault_id.lower(), portal.signing_role_id.rsplit("/", 1)[-1]),
        (portal.resource_group_id.lower(), roles.CONTAINER_APPS_JOBS_OPERATOR),
        (portal.resource_group_id.lower(), portal.mail_role_id.rsplit("/", 1)[-1]),
        (portal.foundry_id.lower(), roles.FOUNDRY_USER),
    }

    def check() -> None:
        assert {item.key for item in granted(deploy)} == expected_deploy
        assert {item.key for item in granted(app)} == expected_app

    eventually(check)
    # ポータルの ID は、GitHub Actions からは使えない。
    credentials = f"{portal.identity_id}/federatedIdentityCredentials"
    assert not list(arm.list(credentials, seed.FEDERATED_CREDENTIAL_API))


@pytest.mark.req("FR-IAM-04")
def test_role_delegation_is_limited_by_condition(
    arm: ArmClient,
    platform: Platform,
    stacks: list[Stack],
    policy_roles: dict[str, str],
    hierarchies: dict[str, dict[str, Any]],
    granted: Callable[[str], list[Any]],
) -> None:
    """ロールを割り当てる権限を持つ ID は、割り当て先（とロール）を条件で絞ってあること。

    例外は 2 つ。bootstrap は、サブスクリプションを管理グループの間で動かすために、本番の階層で
    条件のない権限（ユーザーアクセス管理者）を持つ。自分で作った管理グループの所有者にもなる。
    vending は、払い出したサブスクリプションの所有者になる（使う人にロールを割り当てるため。
    どのサブスクリプションかは、vending のロールのテストが確かめる）。
    """
    principal_ids = {
        name: _identity(arm, platform, name)["properties"]["principalId"]
        for name in _identity_names(stacks)
    }
    root = naming.management_group_resource_id(naming.management_group_ids(platform)["root"])
    bootstrap_only = {
        (root.lower(), roles.USER_ACCESS_ADMINISTRATOR),
        *_created_group_ownership(hierarchies),
    }
    custom_roles = naming.custom_role_ids(platform)
    custom_dns = naming.platform_resources(platform)["custom_dns_resource_group_id"].lower()

    for name, principal_id in principal_ids.items():
        for item in granted(principal_id):
            if item.role in {roles.OWNER, roles.USER_ACCESS_ADMINISTRATOR}:
                # 所有者に相当するロールは、決まった場所以外には与えない。
                if name == "vending":
                    assert item.role == roles.OWNER and item.scope.count("/") == 2, item.key
                else:
                    assert name == "bootstrap" and item.key in bootstrap_only, (name, item.scope)
                continue
            if item.role != roles.RBAC_ADMINISTRATOR:
                continue
            assert item.condition, f"{name}: {item.scope} の割り当てに条件がない"
            assert "'ServicePrincipal'" in item.condition
            if name == "connectivity":
                # vending に、カスタムのゾーンを作るロールと、ロールを割り当てる権限だけを渡せる。
                assert principal_ids["vending"] in item.condition
                assert custom_roles["vending_dns"] in item.condition
                assert roles.RBAC_ADMINISTRATOR in item.condition
            if name == "vending":
                # カスタムのゾーンの置き場所で、使う人に、レコードの登録と閲覧者だけを渡せる。
                assert item.scope.lower() == custom_dns, item.scope
                assert custom_roles["dns_records"] in item.condition
                assert roles.READER in item.condition
                assert roles.OWNER not in item.condition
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


@pytest.mark.req("FR-IAM-04")
def test_control_plane_subscription_stays_outside_the_hierarchy(
    platform: Platform, descendants: Callable[[str], list[dict[str, Any]]]
) -> None:
    """常設部分のサブスクリプションが、基盤の階層（本番、検証用）の外にあること。

    基盤のポリシーと、基盤を作る ID の権限が、常設部分に及ばないようにするため。
    """
    for group_id in naming.management_group_ids(platform).values():
        inside = {item["name"].lower() for item in descendants(group_id)}
        assert platform.control_plane_subscription_id.lower() not in inside, group_id


@pytest.mark.req("FR-GOV-05")
def test_platform_subscriptions_are_inside_the_hierarchy(
    platform: Platform, descendants: Callable[[str], list[dict[str, Any]]]
) -> None:
    """基盤用サブスクリプションが、基盤をデプロイしていない間も、最上位の管理グループの下にあること。"""
    root = naming.management_group_ids(platform)["root"]
    inside = {item["name"].lower() for item in descendants(root)}

    assert {value.lower() for value in platform.subscriptions.values()} <= inside


@pytest.mark.req("FR-GOV-05")
def test_new_subscriptions_land_inside_the_hierarchy(arm: ArmClient, platform: Platform) -> None:
    """管理グループを指定せずに作ったサブスクリプションが、階層の外（テナント直下）に置かれないこと。"""
    settings = arm.get(f"{seed.tenant_root_id(platform)}/settings/default", MANAGEMENT_GROUP_API)
    properties = settings["properties"]
    root = naming.management_group_ids(platform)["root"]

    assert properties["defaultManagementGroup"] == root
    # 権限のない人が、階層の外に管理グループを作れないこと。
    assert properties["requireAuthorizationForGroupCreation"] is True


@pytest.mark.req("NFR-CST-06")
def test_control_plane_subscription_has_a_budget_that_notifies(
    arm: ArmClient, platform: Platform
) -> None:
    """常設部分のサブスクリプションにも、基盤用と同じ通知の予算があること（基盤を削除しても残る）。"""
    budget_id = (
        f"/subscriptions/{platform.control_plane_subscription_id}/providers/"
        f"Microsoft.Consumption/budgets/budget-{platform.root_id}-control-plane"
    )
    found = arm.get_or_none(budget_id, BUDGET_API)
    if platform.control_plane_budget is None:
        assert found is None
        return
    assert found is not None
    budget = found["properties"]
    assert budget["amount"] == platform.control_plane_budget
    assert budget["timeGrain"] == "Monthly"
    notifications = [item for item in budget["notifications"].values() if item["enabled"]]
    contacts = sorted(platform.contacts["platform_alerts"])
    assert all(sorted(item["contactEmails"]) == contacts for item in notifications)
    kinds = {(item["thresholdType"], int(item["threshold"])) for item in notifications}
    assert {("Forecasted", 100), ("Actual", 100)} <= kinds
