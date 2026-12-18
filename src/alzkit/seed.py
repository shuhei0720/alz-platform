"""種まき。パイプラインが自分で動けるようになるまでの最小限を、人の権限で作る。

作るもの（すべて常設部分。基盤を削除しても残す）:

- state 用のストレージアカウントと、`bootstrap` スタックの state を置くコンテナー
- state 用のストレージアカウントを削除させないポリシー
- CI 用の ID のうち `plan` と `bootstrap`。このリポジトリの GitHub Actions だけを信頼する
- 最上位の管理グループ（基盤の置き場所）と、テナント全体の管理グループの設定
- 上の 2 つの ID へのロール割り当て

基盤用サブスクリプションが最上位の管理グループの外にあれば、その直下へ移す。
以前の種まきが作り、今は要らなくなったもの（ロール割り当て、削除ロック）は消す。

Terraform の state を置く場所そのものを作るので、Terraform では管理しない。
何度実行しても同じ結果になる。`plan` は読み取りだけで、何が変わるかを表示する。

    uv run alzkit seed plan
    uv run alzkit seed apply
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from alzkit import naming, roles
from alzkit.arm import PROVIDER_API_VERSION, ArmWriter
from alzkit.config import Platform

RESOURCE_GROUP_API = "2021-04-01"
STORAGE_API = "2023-05-01"
IDENTITY_API = "2023-01-31"
MANAGEMENT_GROUP_API = "2023-04-01"
ROLE_ASSIGNMENT_API = "2022-04-01"
POLICY_DEFINITION_API = "2023-04-01"
POLICY_ASSIGNMENT_API = "2024-04-01"
LOCK_API = "2020-05-01"

# 種まきが作る ID。ほかの ID は bootstrap スタックが作る。
IDENTITIES = ("plan", "bootstrap")
# 常設部分のサブスクリプションで、種まきが作るリソースに必要なリソースプロバイダー。
PROVIDERS = ("Microsoft.Storage", "Microsoft.ManagedIdentity")
STATE_RETENTION_DAYS = 30
SEED_FILE = "seed.yaml"
SEED_FILE_HEADER = (
    "# `alzkit seed apply` が書く。手で編集しない。\n"
    "# パイプラインが最初に Azure へサインインするときに使う ID。秘密ではない。\n"
)

CREATE = "create"
UPDATE = "update"
DELETE = "delete"
NONE = "none"
PENDING = "pending"

SYMBOLS = {
    CREATE: "+ 作成    ",
    UPDATE: "~ 変更    ",
    DELETE: "- 削除    ",
    NONE: "= 変更なし",
    PENDING: "+ 作成    ",
}


@dataclass(frozen=True)
class Resource:
    """あるべきリソース。`body` に書いた項目だけを、実際の値と比べる。"""

    title: str
    path: str
    api_version: str
    body: Mapping[str, Any]


@dataclass(frozen=True)
class Change:
    action: str
    title: str
    path: str
    differences: tuple[str, ...] = ()

    def __str__(self) -> str:
        lines = [f"{SYMBOLS[self.action]} {self.title}"]
        lines += [f"             {difference}" for difference in self.differences]
        return "\n".join(lines)


@dataclass(frozen=True)
class RoleAssignment:
    identity: str
    scope: str
    role: str
    condition: str | None = None


@dataclass
class Result:
    changes: list[Change] = field(default_factory=list)
    client_ids: dict[str, str] = field(default_factory=dict)

    @property
    def pending(self) -> list[Change]:
        return [change for change in self.changes if change.action != NONE]


# --- あるべき姿 -------------------------------------------------------------


def tags(platform: Platform) -> dict[str, str]:
    return {**platform.tags, "deployed_by": "alzkit-seed"}


def resource_group(platform: Platform) -> Resource:
    control = naming.control_plane(platform)
    return Resource(
        title=f"リソースグループ {control.resource_group_name}",
        path=control.resource_group_id,
        api_version=RESOURCE_GROUP_API,
        body={"location": control.location, "tags": tags(platform)},
    )


def storage_account(platform: Platform) -> Resource:
    control = naming.control_plane(platform)
    return Resource(
        title=f"state 用のストレージアカウント {control.state_storage_account_name}",
        path=control.state_storage_account_id,
        api_version=STORAGE_API,
        body={
            "location": control.location,
            "kind": "StorageV2",
            # ゾーン障害とリージョン障害の両方で state を失わないようにする。
            "sku": {"name": "Standard_GZRS"},
            "tags": tags(platform),
            "properties": {
                "accessTier": "Hot",
                # アクセスキーと SAS を使えなくする。Entra ID の認証だけを通す。
                "allowSharedKeyAccess": False,
                "defaultToOAuthAuthentication": True,
                "allowBlobPublicAccess": False,
                "allowCrossTenantReplication": False,
                "minimumTlsVersion": "TLS1_2",
                "supportsHttpsTrafficOnly": True,
                # GitHub がホストするランナーから読み書きするので、公開の接続口を使う。
                "publicNetworkAccess": "Enabled",
                "networkAcls": {"defaultAction": "Allow", "bypass": "None"},
            },
        },
    )


def blob_service(platform: Platform) -> Resource:
    control = naming.control_plane(platform)
    retention = {"enabled": True, "days": STATE_RETENTION_DAYS}
    return Resource(
        title="state の保護（バージョン管理、論理削除）",
        path=f"{control.state_storage_account_id}/blobServices/default",
        api_version=STORAGE_API,
        body={
            "properties": {
                "isVersioningEnabled": True,
                "deleteRetentionPolicy": retention,
                "containerDeleteRetentionPolicy": retention,
            }
        },
    )


def state_container(platform: Platform, stack: str) -> Resource:
    control = naming.control_plane(platform)
    name = naming.state_container(stack)
    return Resource(
        title=f"state 用のコンテナー {name}",
        path=f"{control.state_storage_account_id}/blobServices/default/containers/{name}",
        api_version=STORAGE_API,
        body={"properties": {"publicAccess": "None"}},
    )


def state_protection_definition(platform: Platform) -> Resource:
    """名前を指定したストレージアカウントの削除を拒否する、ポリシーの定義。

    削除ロック（CanNotDelete）は使わない。ロックは、ストレージアカウントの下にあるもの
    （コンテナー、コンテナーへのロール割り当て）の削除も止めるので、スタックや ID を減らす変更を
    パイプラインが apply できなくなる。ポリシーなら、止めるのはアカウントそのものの削除だけで済む。
    """
    return Resource(
        title="ポリシー定義: 指定したストレージアカウントを削除させない",
        path=naming.state_protection_definition_id(platform),
        api_version=POLICY_DEFINITION_API,
        body={
            "properties": {
                "displayName": "指定したストレージアカウントを削除させない",
                "description": (
                    "名前を指定したストレージアカウントの削除を拒否する。"
                    "アカウントを含むリソースグループの削除も拒否する。"
                    "アカウントの下のコンテナーやロール割り当ての削除は止めない。"
                ),
                "policyType": "Custom",
                # Indexed でないと、リソースグループごと消す操作を拒否できない。
                "mode": "Indexed",
                "metadata": {"category": "Storage"},
                "parameters": {
                    "storageAccountName": {
                        "type": "String",
                        "metadata": {"displayName": "ストレージアカウントの名前"},
                    }
                },
                "policyRule": {
                    "if": {
                        "allOf": [
                            {"field": "type", "equals": "Microsoft.Storage/storageAccounts"},
                            {"field": "name", "equals": "[parameters('storageAccountName')]"},
                        ]
                    },
                    "then": {
                        "effect": "denyAction",
                        "details": {
                            "actionNames": ["delete"],
                            "cascadeBehaviors": {"resourceGroup": "deny"},
                        },
                    },
                },
            }
        },
    )


def state_protection_assignment(platform: Platform) -> Resource:
    """state 用のストレージアカウントを、削除から守る。"""
    control = naming.control_plane(platform)
    return Resource(
        title="state 用のストレージアカウントを削除させないポリシーの割り当て",
        path=naming.state_protection_assignment_id(platform),
        api_version=POLICY_ASSIGNMENT_API,
        body={
            "properties": {
                # 削除を拒否したときのエラーに、この名前が出る。
                "displayName": "Terraform の state を置くストレージアカウントは削除できない",
                "description": "消すと、基盤を Terraform で管理できなくなる。",
                "policyDefinitionId": naming.state_protection_definition_id(platform),
                "enforcementMode": "Default",
                "parameters": {"storageAccountName": {"value": control.state_storage_account_name}},
            }
        },
    )


def retired_delete_lock(platform: Platform) -> str:
    """以前の種まきが作っていた削除ロック。残っていれば消す。"""
    control = naming.control_plane(platform)
    return f"{control.state_storage_account_id}/providers/Microsoft.Authorization/locks/state"


def identity(platform: Platform, name: str) -> Resource:
    return Resource(
        title=f"CI 用の ID {naming.cicd_identity_name(platform, name)}",
        path=naming.cicd_identity_id(platform, name),
        api_version=IDENTITY_API,
        body={"location": naming.control_plane(platform).location, "tags": tags(platform)},
    )


def federated_credential(platform: Platform, name: str) -> Resource:
    return Resource(
        title=f"GitHub Actions の環境 {name} への信頼",
        path=f"{naming.cicd_identity_id(platform, name)}/federatedIdentityCredentials/github",
        api_version=IDENTITY_API,
        body={
            "properties": {
                "issuer": naming.GITHUB_OIDC_ISSUER,
                "subject": naming.oidc_subject(platform, name),
                "audiences": [naming.ENTRA_TOKEN_EXCHANGE_AUDIENCE],
            }
        },
    )


def tenant_root_id(platform: Platform) -> str:
    return naming.management_group_resource_id(platform.tenant_id)


def management_groups(platform: Platform) -> list[Resource]:
    """最上位の管理グループ。基盤の置き場所で、中身（子の管理グループとポリシー）が基盤。"""
    ids = naming.management_group_ids(platform)
    display_names = {
        ids["root"]: platform.root_display_name,
        ids["canary"]: f"{platform.root_display_name} (canary)",
    }
    return [
        Resource(
            title=f"最上位の管理グループ {group_id}",
            path=naming.management_group_resource_id(group_id),
            api_version=MANAGEMENT_GROUP_API,
            body={
                "name": group_id,
                "properties": {
                    "displayName": display_name,
                    "details": {"parent": {"id": tenant_root_id(platform)}},
                },
            },
        )
        for group_id, display_name in display_names.items()
    ]


def hierarchy_settings(platform: Platform) -> Resource:
    """テナント全体の、管理グループの設定。

    - 管理グループを指定せずに作ったサブスクリプションは、基盤の最上位の管理グループに入る。
      階層の外（テナント直下）に、ポリシーの効かないサブスクリプションができないようにする。
    - 管理グループの作成に権限を求める。既定では、だれでも作れる。
    """
    root = naming.management_group_ids(platform)["root"]
    return Resource(
        title="管理グループの設定（新しいサブスクリプションの置き場所、作成の権限）",
        path=f"{tenant_root_id(platform)}/settings/default",
        api_version=MANAGEMENT_GROUP_API,
        body={
            "properties": {
                # Azure は、管理グループの ID（名前）だけを返す。同じ形で書く。
                "defaultManagementGroup": root,
                "requireAuthorizationForGroupCreation": True,
            }
        },
    )


def role_assignments(platform: Platform) -> list[RoleAssignment]:
    """種まきが作る ID に与える権限。ここにないロールは与えない。"""
    control = naming.control_plane(platform)
    group_ids = naming.management_group_ids(platform)
    root = naming.management_group_resource_id(group_ids["root"])
    canary = naming.management_group_resource_id(group_ids["canary"])
    service_principals_only = roles.only_to_service_principals()
    return [
        # plan: 全体を読めるが、何も変更できない。
        RoleAssignment("plan", tenant_root_id(platform), roles.READER),
        RoleAssignment("plan", control.state_storage_account_id, roles.STORAGE_BLOB_DATA_READER),
        # bootstrap: state コンテナーと CI 用の ID を作る。
        RoleAssignment(
            "bootstrap", control.state_storage_account_id, roles.STORAGE_BLOB_DATA_CONTRIBUTOR
        ),
        RoleAssignment("bootstrap", control.resource_group_id, roles.MANAGED_IDENTITY_CONTRIBUTOR),
        # bootstrap: 最上位の管理グループの下に階層を作り、サブスクリプションを配置する。
        RoleAssignment("bootstrap", root, roles.MANAGEMENT_GROUP_CONTRIBUTOR),
        RoleAssignment("bootstrap", canary, roles.MANAGEMENT_GROUP_CONTRIBUTOR),
        # サブスクリプションを管理グループの間で動かすには、そのサブスクリプションで、条件なしに
        # ロール割り当てを書ける権限が要る（条件つきの権限では Azure が拒否する）。
        # これを持つのは bootstrap だけにする。ほかの CI 用の ID には与えない。
        RoleAssignment("bootstrap", root, roles.USER_ACCESS_ADMINISTRATOR),
        # bootstrap: ほかの CI 用の ID にロールを割り当てる。割り当て先はサービスプリンシパルだけ。
        RoleAssignment("bootstrap", canary, roles.RBAC_ADMINISTRATOR, service_principals_only),
        RoleAssignment(
            "bootstrap",
            f"/subscriptions/{control.subscription_id}",
            roles.RBAC_ADMINISTRATOR,
            service_principals_only,
        ),
    ]


def retired_role_assignments(platform: Platform) -> list[RoleAssignment]:
    """以前の種まきが作り、今は要らなくなったロール割り当て。残っていれば消す。

    基盤用サブスクリプションは最上位の管理グループの下に置くので、権限はそこから継承する。
    """
    root = naming.management_group_resource_id(naming.management_group_ids(platform)["root"])
    return [
        RoleAssignment("bootstrap", root, roles.RBAC_ADMINISTRATOR),
        *(
            RoleAssignment(
                "bootstrap", f"/subscriptions/{subscription_id}", roles.RBAC_ADMINISTRATOR
            )
            for subscription_id in platform.subscriptions.values()
        ),
    ]


def subscription_placement(platform: Platform, subscription_id: str) -> Resource:
    """基盤用サブスクリプションを、最上位の管理グループの直下に置く。"""
    root = naming.management_group_ids(platform)["root"]
    return Resource(
        title=f"サブスクリプション {subscription_id} を {root} の下へ移す",
        path=f"{naming.management_group_resource_id(root)}/subscriptions/{subscription_id}",
        api_version=MANAGEMENT_GROUP_API,
        body={},
    )


def role_assignment(assignment: RoleAssignment, principal_id: str) -> Resource:
    role_name = roles.NAMES[assignment.role]
    limited = "（条件つき）" if assignment.condition else ""
    return Resource(
        title=f"{assignment.identity} に {role_name}{limited}: {_short_scope(assignment.scope)}",
        path=roles.assignment_id(assignment.scope, assignment.role, principal_id),
        api_version=ROLE_ASSIGNMENT_API,
        body={
            "properties": {
                "roleDefinitionId": roles.definition_id(assignment.role),
                "principalId": principal_id,
                "principalType": "ServicePrincipal",
                "condition": assignment.condition,
                "conditionVersion": roles.CONDITION_VERSION if assignment.condition else None,
            }
        },
    )


def _short_scope(scope: str) -> str:
    parts = scope.strip("/").split("/")
    return "/".join(parts[-2:])


# --- 比較 -------------------------------------------------------------------


def differences(desired: Any, actual: Any, path: str = "") -> Iterator[str]:
    """`desired` に書いた項目のうち、`actual` と違うものを「項目: 今の値 → あるべき値」で返す。"""
    if isinstance(desired, Mapping):
        actual_mapping = actual if isinstance(actual, Mapping) else {}
        for key, value in desired.items():
            yield from differences(value, actual_mapping.get(key), f"{path}.{key}" if path else key)
    elif not _same(path, desired, actual):
        yield f"{path}: {actual!r} → {desired!r}"


def _same(path: str, desired: Any, actual: Any) -> bool:
    if isinstance(desired, str) and isinstance(actual, str):
        if path.endswith("roleDefinitionId"):
            # 実際の値は、スコープによって前半が変わる。末尾の ID で比べる。
            return desired.rsplit("/", 1)[-1].lower() == actual.rsplit("/", 1)[-1].lower()
        if path.endswith("condition"):
            return desired.split() == actual.split()
        if desired.startswith("/"):
            return desired.lower() == actual.lower()
    return desired == actual


# --- 実行 -------------------------------------------------------------------


class Seeder:
    def __init__(self, arm: ArmWriter, *, apply: bool) -> None:
        self._arm = arm
        self._apply = apply
        self.result = Result()

    def provider(self, subscription_id: str, namespace: str) -> None:
        path = f"/subscriptions/{subscription_id}/providers/{namespace}"
        title = f"リソースプロバイダー {namespace} の登録"
        state = self._arm.get(path, PROVIDER_API_VERSION).get("registrationState")
        if state == "Registered":
            self.result.changes.append(Change(NONE, title, path))
            return
        self.result.changes.append(
            Change(UPDATE, title, path, (f"registrationState: {state!r} → 'Registered'",))
        )
        if self._apply:
            self._arm.register_provider(subscription_id, namespace)

    def ensure(self, resource: Resource) -> dict[str, Any] | None:
        """リソースをあるべき姿にする。今の状態（plan で、まだなければ None）を返す。"""
        current = self._arm.get_or_none(resource.path, resource.api_version)
        found = () if current is None else tuple(differences(resource.body, current))
        action = CREATE if current is None else UPDATE if found else NONE
        self.result.changes.append(Change(action, resource.title, resource.path, found))
        if action != NONE and self._apply:
            current = self._arm.put(resource.path, resource.api_version, dict(resource.body))
        return current

    def absent(self, title: str, path: str, api_version: str) -> None:
        """リソースがあれば消す。"""
        if self._arm.get_or_none(path, api_version) is None:
            return
        self.result.changes.append(Change(DELETE, title, path))
        if self._apply:
            self._arm.delete(path, api_version)

    def inside(self, platform: Platform) -> set[str] | None:
        """最上位の管理グループの下（子孫を含む）にあるサブスクリプション。

        管理グループがなければ None。
        """
        root = naming.management_group_resource_id(naming.management_group_ids(platform)["root"])
        if self._arm.get_or_none(root, MANAGEMENT_GROUP_API) is None:
            return None
        return {
            item["name"].lower()
            for item in self._arm.list(f"{root}/descendants", MANAGEMENT_GROUP_API)
            if item["type"].lower().endswith("/subscriptions")
        }

    def place(self, platform: Platform, subscription_id: str, inside: set[str] | None) -> None:
        """基盤用サブスクリプションが階層の外にあれば、最上位の管理グループの直下へ移す。

        すでに階層の中（子孫の管理グループを含む）にあれば動かさない。配置はパイプラインが行う。
        """
        resource = subscription_placement(platform, subscription_id)
        if inside is not None and subscription_id.lower() in inside:
            self.result.changes.append(Change(NONE, resource.title, resource.path))
            return
        self.result.changes.append(Change(UPDATE, resource.title, resource.path))
        if self._apply:
            self._arm.put(resource.path, resource.api_version, dict(resource.body))

    def pending(self, title: str) -> None:
        """前のリソースがまだないので、中身を決められないもの。plan でだけ起こる。"""
        self.result.changes.append(Change(PENDING, title, ""))


def run(platform: Platform, arm: ArmWriter, *, apply: bool) -> Result:
    """種まきを実行する。`apply` が False なら、読み取りだけで差分を返す。"""
    seeder = Seeder(arm, apply=apply)
    control = naming.control_plane(platform)

    for namespace in PROVIDERS:
        seeder.provider(control.subscription_id, namespace)

    seeder.ensure(resource_group(platform))
    seeder.ensure(storage_account(platform))
    seeder.ensure(blob_service(platform))
    seeder.ensure(state_container(platform, "bootstrap"))
    # 新しい守りを作ってから、古い守り（削除ロック）を外す。
    seeder.ensure(state_protection_definition(platform))
    seeder.ensure(state_protection_assignment(platform))
    seeder.absent(
        "（不要になった）state 用のストレージアカウントの削除ロック",
        retired_delete_lock(platform),
        LOCK_API,
    )

    principal_ids: dict[str, str] = {}
    for name in IDENTITIES:
        current = seeder.ensure(identity(platform, name))
        if current is not None:
            principal_ids[name] = current["properties"]["principalId"]
            seeder.result.client_ids[name] = current["properties"]["clientId"]
        seeder.ensure(federated_credential(platform, name))

    for group in management_groups(platform):
        seeder.ensure(group)
    seeder.ensure(hierarchy_settings(platform))

    inside = seeder.inside(platform)
    for subscription_id in platform.subscriptions.values():
        seeder.place(platform, subscription_id, inside)

    for assignment in role_assignments(platform):
        if assignment.identity in principal_ids:
            seeder.ensure(role_assignment(assignment, principal_ids[assignment.identity]))
        else:
            role_name = roles.NAMES[assignment.role]
            seeder.pending(
                f"{assignment.identity} に {role_name}: {_short_scope(assignment.scope)}"
            )

    # 新しい権限を与えてから、古い権限を消す。
    for assignment in retired_role_assignments(platform):
        if assignment.identity in principal_ids:
            retired = role_assignment(assignment, principal_ids[assignment.identity])
            seeder.absent(f"（不要になった）{retired.title}", retired.path, retired.api_version)

    return seeder.result


def write_seed_file(config_dir: Path, result: Result) -> bool:
    """plan 用の ID のクライアント ID を設定に書く。内容が変わったら True。"""
    path = config_dir / SEED_FILE
    content = f'{SEED_FILE_HEADER}\nplan_client_id: "{result.client_ids["plan"]}"\n'
    if path.is_file() and path.read_text(encoding="utf-8") == content:
        return False
    path.write_text(content, encoding="utf-8")
    return True
