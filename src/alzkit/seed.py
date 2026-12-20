"""種まき。パイプラインが自分で動けるようになるまでの最小限を、人の権限で作る。

作るもの（すべて常設部分。基盤を削除しても残す）:

- state 用のストレージアカウントと、`bootstrap` スタックの state を置くコンテナー
- state 用のストレージアカウントを削除させないポリシー
- CI 用の ID のうち `plan`、`bootstrap`、`directory`。このリポジトリの GitHub Actions だけを信頼する
- CI 用の ID とポータルの ID への、Microsoft Graph の権限（チームとアプリの登録。
  docs/adr/ADR-0038）。Graph の権限を与えられるのは、テナントの管理者だけ。`directory` は、
  この権限を使ってすぐに動けるように、bootstrap スタックではなく、ここで作る
- テナントの既定の利用者の権限。グループ、アプリの登録、テナントは、申請（チームの定義）で
  だけ作る
- 最上位の管理グループ（基盤の置き場所）と、テナント全体の管理グループの設定
- 上の ID へのロール割り当て
- ポータルの置き場所（リソースグループ、ストレージアカウント、Container Apps の環境）と、
  サインイン用のアプリ登録。アプリ登録は Entra ID のオブジェクトで、パイプラインの ID には作れない。
  サインイン先の URL が Container Apps の環境ごとに決まるので、環境もここで作る
- ポータルの記録を置くテーブルと、GitHub App の秘密鍵を置くキーコンテナー、その鍵の取り込みと
  署名だけができるロール。CI 用の ID には、キーコンテナーやロールを作る権限を与えない
- エージェントの置き場所（Foundry のリソース）と、共通と基盤管理者用のプロジェクト、その ID の権限
  （docs/adr/ADR-0036）。最上位の管理グループへのロールの割り当てを、CI 用の ID にさせない
- Entra ID のログ（監査ログ、サインインログ）を、運用ログのワークスペースへ送る診断設定。
  テナント全体の設定で、テナントの管理者の権限が要る。ワークスペースは最初のデプロイで
  management スタックが作るので、デプロイの後に、もう一度実行したときに作る

基盤用サブスクリプションが最上位の管理グループの外にあれば、その直下へ移す。

Terraform の state を置く場所そのものを作るので、Terraform では管理しない。
何度実行しても同じ結果になる。`plan` は読み取りだけで、何が変わるかを表示する。

    uv run alzkit seed plan
    uv run alzkit seed apply
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from alzkit import naming, roles
from alzkit.arm import PROVIDER_API_VERSION, ArmError, ArmWriter
from alzkit.config import Platform
from alzkit.graph import GRAPH_BETA, GraphClient, GraphError

RESOURCE_GROUP_API = "2025-04-01"
STORAGE_API = "2026-09-01"
IDENTITY_API = "2024-11-30"
# 柔軟なフェデレーション資格情報（claimsMatchingExpression）は、プレビュー版にしかない。
FEDERATED_CREDENTIAL_API = "2025-05-31-preview"
MANAGEMENT_GROUP_API = "2023-04-01"
ROLE_ASSIGNMENT_API = "2022-04-01"
POLICY_DEFINITION_API = "2026-07-01"
POLICY_ASSIGNMENT_API = "2026-07-01"
# Defender for Cloud が、サブスクリプションに自動で置く MCSB の割り当ての名前。
DEFAULT_BENCHMARK = "SecurityCenterBuiltIn"
CONTAINER_APPS_API = "2026-07-01"
KEY_VAULT_API = "2026-05-15"
ROLE_DEFINITION_API = "2022-04-01"
COGNITIVE_SERVICES_API = "2026-11-01"
# Entra ID の診断設定。Azure が受け付けるのは、この版だけ。
ENTRA_DIAGNOSTICS_API = "2017-04-01"
ENTRA_DIAGNOSTICS = "/providers/microsoft.aadiam/diagnosticSettings"
WORKSPACE_API = "2026-03-01"

# Azure Resource Manager の MCP サーバー。エージェントが、プロジェクトの ID で Azure を読む。
# テナントにサービスプリンシパルがないと、ID がこの MCP サーバーあてのトークンを取れない。
ARM_MCP_APP_ID = "22bfbae3-f4e7-485f-be43-8cee15065084"
ARM_MCP_URL = "https://mcp.management.azure.com"
ARM_MCP_CONNECTION = "arm-mcp"

# 種まきが作る ID。ほかの ID は bootstrap スタックが作る。
IDENTITIES = ("plan", "bootstrap", "directory")

# Microsoft Graph の権限（アプリケーションの権限）。ID ごとに、ここにあるものだけを与え、
# ほかは外す。
# - plan:      チームとアプリの登録の plan に、読むだけ
# - directory: チームのグループとアプリの登録を作る。変えられるのは、自分が所有者のものだけ。
#              読むのはテナント全体（削除済みの項目に、同じ名前のアプリが残っていないかを見る）
# - ポータル:  チームのメンバーの足し引き（所有者のグループだけ）、アカウントの作成
GRAPH_PERMISSIONS = {
    "plan": ("Application.Read.All", "Group.ReadBasic.All", "User.ReadBasic.All"),
    "directory": (
        "Application.Read.All",
        "Application.ReadWrite.OwnedBy",
        "Group.Create",
        "User.ReadBasic.All",
    ),
}
# 最初のデプロイで bootstrap スタックが作る CI 用の ID。それまでは与えられない。
# - vending: 払い出しの使う人に書いたチームの、グループの ID を、一意な名前で探す。
#            チームのアプリは、アプリの登録を一意な名前で探し、そのサービスプリンシパルの ID を読む
DEPLOYED_GRAPH_PERMISSIONS = {
    "vending": ("Application.Read.All", "Group.ReadBasic.All"),
}
PORTAL_GRAPH_PERMISSIONS = (
    "Application.Read.All",
    "Group.Create",
    "Group.ReadBasic.All",
    "User.Create",
    "User.ReadBasic.All",
)

# テナントの既定の利用者の権限。グループ、アプリの登録、テナント、エージェント ID の
# ブループリントは、利用者に作らせない（グループとアプリの登録は、申請で作る）。
# ゲストの招待は、管理者とゲストの招待元のロールを持つ人だけ（ポータルでは招待しない）。
# allowedToCreateAgentIdentityBlueprints は beta にしかない（2026-12、実テナントで確かめた）。
# v1.0 に入るまで、この設定は beta で読み書きする。
AUTHORIZATION_POLICY_PATH = f"{GRAPH_BETA}/policies/authorizationPolicy/authorizationPolicy"
AUTHORIZATION_POLICY = {
    "allowInvitesFrom": "adminsAndGuestInviters",
    "defaultUserRolePermissions": {
        "allowedToCreateAgentIdentityBlueprints": False,
        "allowedToCreateApps": False,
        "allowedToCreateSecurityGroups": False,
        "allowedToCreateTenants": False,
    },
}
# 作ったばかりの ID は、Graph からまだ見えないことがある。見えるまで待つ回数と間隔（秒）。
GRAPH_WAIT_TRIES = 12
GRAPH_WAIT_SECONDS = 10
# 常設部分のサブスクリプションで、種まきが作るリソースに必要なリソースプロバイダー。
PROVIDERS = (
    "Microsoft.Storage",
    "Microsoft.ManagedIdentity",
    "Microsoft.App",
    "Microsoft.KeyVault",
    # 定期通知のメール（Communication Services）。メールでも送るときに、ポータルのスタックが作る。
    "Microsoft.Communication",
    # エージェント（Foundry）。
    "Microsoft.CognitiveServices",
)
# 本番の階層の最上位の管理グループに登録するリソースプロバイダー。
# ネットワークの管理（AVNM）が、管理グループを範囲にするのに要る。
GROUP_PROVIDERS = ("Microsoft.Network",)
STATE_RETENTION_DAYS = 30
SEED_FILE = "seed.yaml"
SEED_FILE_HEADER = (
    "# `alzkit seed apply` が書く。手で編集しない。どれも秘密ではない。\n"
    "#\n"
    "# plan_client_id:   パイプラインが最初に Azure へサインインするときに使う ID\n"
    "# portal_client_id: ポータルのサインイン用のアプリ登録\n"
    "# portal_hostname:  ポータルのホスト名\n"
    "# region:           常設部分を置いたリージョン（種まきのときの主リージョン）と、その短縮名。\n"
    "#                   常設部分の名前に入っているので、主リージョンは、種まきの後は変えられない\n"
)

# ポータルの基盤管理者を表すアプリロール。ID は、アプリ登録の中で変わらないようにここで決める。
ADMIN_ROLE = "admin"
ADMIN_ROLE_ID = str(uuid.uuid5(uuid.UUID("6f2a6f0e-6b1c-4b7a-9a52-0d4c2a3f7b11"), "portal/admin"))
# Microsoft Graph。サインインに要る委任のアクセス許可（下の SIGN_IN_SCOPES）の持ち主。
MICROSOFT_GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000"
# サインインで受け取る情報。だれか（openid）、名前（profile）、メールアドレス（email）。
SIGN_IN_SCOPES = "openid profile email"

CREATE = "create"
UPDATE = "update"
NONE = "none"
DELETE = "delete"
PENDING = "pending"
ALWAYS = "always"
# 最初のデプロイで作るものが要るので、デプロイが終わるまで作れないもの。
AFTER_DEPLOY = "after-deploy"

SYMBOLS = {
    CREATE: "+ 作成    ",
    UPDATE: "~ 変更    ",
    NONE: "= 変更なし",
    DELETE: "- 削除    ",
    PENDING: "+ 作成    ",
    ALWAYS: "> 毎回実行",
    AFTER_DEPLOY: "… デプロイ後",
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
    portal_client_id: str | None = None
    portal_hostname: str | None = None

    @property
    def pending(self) -> list[Change]:
        return [
            change for change in self.changes if change.action not in (NONE, ALWAYS, AFTER_DEPLOY)
        ]

    @property
    def after_deploy(self) -> list[Change]:
        return [change for change in self.changes if change.action == AFTER_DEPLOY]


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


def _storage_account(platform: Platform, title: str, path: str, sku: str) -> Resource:
    return Resource(
        title=title,
        path=path,
        api_version=STORAGE_API,
        body={
            "location": naming.control_plane(platform).location,
            "kind": "StorageV2",
            "sku": {"name": sku},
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


def storage_account(platform: Platform) -> Resource:
    control = naming.control_plane(platform)
    return _storage_account(
        platform,
        f"state 用のストレージアカウント {control.state_storage_account_name}",
        control.state_storage_account_id,
        # ゾーン障害とリージョン障害の両方で state を失わないようにする。
        "Standard_GZRS",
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


def _protection_assignment(
    platform: Platform, title: str, path: str, account: str, display_name: str, description: str
) -> Resource:
    return Resource(
        title=title,
        path=path,
        api_version=POLICY_ASSIGNMENT_API,
        body={
            "properties": {
                # 削除を拒否したときのエラーに、この名前が出る。
                "displayName": display_name,
                "description": description,
                "policyDefinitionId": naming.state_protection_definition_id(platform),
                "enforcementMode": "Default",
                "parameters": {"storageAccountName": {"value": account}},
            }
        },
    )


def state_protection_assignment(platform: Platform) -> Resource:
    """state 用のストレージアカウントを、削除から守る。"""
    return _protection_assignment(
        platform,
        "state 用のストレージアカウントを削除させないポリシーの割り当て",
        naming.state_protection_assignment_id(platform),
        naming.control_plane(platform).state_storage_account_name,
        "Terraform の state を置くストレージアカウントは削除できない",
        "消すと、基盤を Terraform で管理できなくなる。",
    )


# --- ポータルの置き場所 -------------------------------------------------------


def portal_resource_group(platform: Platform) -> Resource:
    portal = naming.portal(platform)
    return Resource(
        title=f"リソースグループ {portal.resource_group_name}",
        path=portal.resource_group_id,
        api_version=RESOURCE_GROUP_API,
        body={"location": naming.control_plane(platform).location, "tags": tags(platform)},
    )


def portal_storage_account(platform: Platform) -> Resource:
    """申請の記録（テーブル）と、ポータルの配布物（Blob）を置く。"""
    portal = naming.portal(platform)
    return _storage_account(
        platform,
        f"ポータル用のストレージアカウント {portal.storage_account_name}",
        portal.storage_account_id,
        # ゾーン障害で申請の記録を失わないようにする。リージョン障害への備えは、費用に見合わない。
        "Standard_ZRS",
    )


def releases_container(platform: Platform) -> Resource:
    portal = naming.portal(platform)
    return Resource(
        title=f"ポータルの配布物を置くコンテナー {portal.releases_container_name}",
        path=portal.releases_container_id,
        api_version=STORAGE_API,
        body={"properties": {"publicAccess": "None"}},
    )


def records_table(platform: Platform) -> Resource:
    portal = naming.portal(platform)
    return Resource(
        title=f"ポータルの記録を置くテーブル {portal.records_table_name}",
        path=portal.records_table_id,
        api_version=STORAGE_API,
        body={},
    )


def portal_vault(platform: Platform) -> Resource:
    """GitHub App の秘密鍵を置くキーコンテナー。置くのは、取り出せない鍵 1 つだけ。"""
    portal = naming.portal(platform)
    return Resource(
        title=f"キーコンテナー {portal.vault_name}",
        path=portal.vault_id,
        api_version=KEY_VAULT_API,
        body={
            "location": naming.control_plane(platform).location,
            "tags": tags(platform),
            "properties": {
                "tenantId": platform.tenant_id,
                # 従量課金だけ。鍵を使った回数にだけ、費用がかかる。
                "sku": {"family": "A", "name": "standard"},
                # 権限は、Azure のロールで決める。キーコンテナーごとのアクセスポリシーは使わない。
                "enableRbacAuthorization": True,
                # 消しても、7 日は元に戻せる。その間は、だれも完全には消せない。
                "enableSoftDelete": True,
                "softDeleteRetentionInDays": 7,
                "enablePurgeProtection": True,
                # ポータル（Container Apps）は決まったアドレスを持たないので、公開の接続口を使う。
                # 通すのは、Entra ID の認証とロールだけ。
                "publicNetworkAccess": "Enabled",
                "networkAcls": {"defaultAction": "Allow", "bypass": "None"},
            },
        },
    )


# GitHub App の秘密鍵について、ポータルができること。鍵そのものは、だれも取り出せない。
SIGNING_ACTIONS = (
    "Microsoft.KeyVault/vaults/keys/import/action",
    "Microsoft.KeyVault/vaults/keys/read",
    "Microsoft.KeyVault/vaults/keys/sign/action",
)


def portal_signing_role(platform: Platform) -> Resource:
    """ポータルに与える、鍵の取り込みと署名だけができるロール。

    組み込みロールには、ちょうどよいものがない（署名できるロールは取り込めず、取り込めるロールは
    削除もできる）。割り当てられる範囲は、ポータルのリソースグループだけにする。
    """
    portal = naming.portal(platform)
    return Resource(
        title=f"ロール {portal.signing_role_name}",
        path=portal.signing_role_id,
        api_version=ROLE_DEFINITION_API,
        body={
            "properties": {
                "roleName": portal.signing_role_name,
                "description": "GitHub App の秘密鍵を取り込み、その鍵で署名する操作だけを持つ。",
                "type": "CustomRole",
                "assignableScopes": [portal.resource_group_id],
                "permissions": [
                    {
                        "actions": [],
                        "notActions": [],
                        "dataActions": list(SIGNING_ACTIONS),
                        "notDataActions": [],
                    }
                ],
            }
        },
    )


# 定期通知のメールについて、ポータルができること。Azure は、送信の権限を、送信の窓口
# （Communication Services）の書き込みで判定する。閲覧者では断られ、この 2 つで送れることを、
# 実環境で確かめた。
# 鍵の取り出し、窓口の削除、送信元のドメインの変更はできない。
MAIL_ACTIONS = (
    "Microsoft.Communication/CommunicationServices/Read",
    "Microsoft.Communication/CommunicationServices/Write",
)


def portal_mail_role(platform: Platform) -> Resource:
    """ポータルに与える、定期通知のメールを送るためのロール。

    組み込みロール（Communication and Email Service Owner）は、鍵の取り出しや削除もできて広すぎる。
    割り当てられる範囲は、ポータルのリソースグループだけにする。
    """
    portal = naming.portal(platform)
    return Resource(
        title=f"ロール {portal.mail_role_name}",
        path=portal.mail_role_id,
        api_version=ROLE_DEFINITION_API,
        body={
            "properties": {
                "roleName": portal.mail_role_name,
                "description": "定期通知のメールを、Communication Services で送る操作だけを持つ。",
                "type": "CustomRole",
                "assignableScopes": [portal.resource_group_id],
                "permissions": [
                    {
                        "actions": list(MAIL_ACTIONS),
                        "notActions": [],
                        "dataActions": [],
                        "notDataActions": [],
                    }
                ],
            }
        },
    )


def portal_protection_assignment(platform: Platform) -> Resource:
    """ポータル用のストレージアカウントを、削除から守る。"""
    return _protection_assignment(
        platform,
        "ポータル用のストレージアカウントを削除させないポリシーの割り当て",
        naming.portal_protection_assignment_id(platform),
        naming.portal(platform).storage_account_name,
        "ポータルの申請の記録を置くストレージアカウントは削除できない",
        "消すと、申請と承認の記録を失う。",
    )


def portal_environment(platform: Platform) -> Resource:
    """ポータルを動かす Container Apps の環境。

    ポータルのホスト名は、環境ごとに決まる。サインイン用のアプリ登録に、その URL を登録するので、
    環境は種まきで作る。
    """
    portal = naming.portal(platform)
    return Resource(
        title=f"Container Apps の環境 {portal.environment_name}",
        path=portal.environment_id,
        api_version=CONTAINER_APPS_API,
        body={
            "location": naming.control_plane(platform).location,
            "tags": tags(platform),
            "properties": {
                # 従量課金だけ。使っていない間は、費用がかからない。
                "workloadProfiles": [{"name": "Consumption", "workloadProfileType": "Consumption"}],
                # コンテナーの出力は保存しない。保存すると、取り込んだ量に応じて費用がかかる。
                "appLogsConfiguration": {"destination": None},
                "zoneRedundant": False,
            },
        },
    )


# --- エージェントの置き場所 ---------------------------------------------------


def foundry(platform: Platform) -> Resource:
    """エージェントの置き場所（Foundry のリソース）。

    使った分だけの課金で、置くだけなら費用はかからない。
    """
    portal = naming.portal(platform)
    return Resource(
        title=f"Foundry のリソース {portal.foundry_name}",
        path=portal.foundry_id,
        api_version=COGNITIVE_SERVICES_API,
        body={
            "location": naming.control_plane(platform).location,
            "tags": tags(platform),
            "kind": "AIServices",
            "sku": {"name": "S0"},
            "properties": {
                # 接続先のホスト名になる。Entra ID の認証に要る。
                "customSubDomainName": portal.foundry_name,
                "allowProjectManagement": True,
                # 鍵での認証は使わない。マネージド ID と Entra ID の認証だけ。
                "disableLocalAuth": True,
                # ポータル（Container Apps）は決まったアドレスを持たないので、公開の接続口を使う。
                "publicNetworkAccess": "Enabled",
            },
        },
    )


def agent_project(platform: Platform, name: str, description: str) -> Resource:
    """エージェントのプロジェクト。マネージド ID が、ARM MCP サーバーで Azure を読む。"""
    portal = naming.portal(platform)
    return Resource(
        title=f"エージェントのプロジェクト {name}",
        path=f"{portal.foundry_id}/projects/{name}",
        api_version=COGNITIVE_SERVICES_API,
        body={
            "location": naming.control_plane(platform).location,
            "tags": tags(platform),
            "identity": {"type": "SystemAssigned"},
            "properties": {"displayName": name, "description": description},
        },
    )


def arm_mcp_connection(project_path: str) -> Resource:
    """ARM MCP サーバーへの接続。プロジェクトのマネージド ID で認証する（鍵を持たない）。"""
    audience = f"api://{ARM_MCP_APP_ID}"
    return Resource(
        title=f"ARM MCP サーバーへの接続: {project_path.rsplit('/', 1)[-1]}",
        path=f"{project_path}/connections/{ARM_MCP_CONNECTION}",
        api_version=COGNITIVE_SERVICES_API,
        body={
            "properties": {
                "category": "RemoteTool",
                "target": ARM_MCP_URL,
                "authType": "ProjectManagedIdentity",
                "audience": audience,
                "metadata": {"type": "generic_mcp", "audience": audience},
            }
        },
    )


# 払い出しのスタックが、払い出しごとのプロジェクトと、その接続を作るための操作。
AGENT_PROJECT_ACTIONS = (
    "Microsoft.CognitiveServices/accounts/read",
    "Microsoft.CognitiveServices/accounts/projects/read",
    "Microsoft.CognitiveServices/accounts/projects/write",
    "Microsoft.CognitiveServices/accounts/projects/delete",
    "Microsoft.CognitiveServices/accounts/projects/connections/read",
    "Microsoft.CognitiveServices/accounts/projects/connections/write",
    "Microsoft.CognitiveServices/accounts/projects/connections/delete",
)
# ポータルのスタックが、モデルとコンテンツフィルターを置くための操作。
AGENT_MODEL_ACTIONS = (
    "Microsoft.CognitiveServices/accounts/read",
    "Microsoft.CognitiveServices/accounts/deployments/read",
    "Microsoft.CognitiveServices/accounts/deployments/write",
    "Microsoft.CognitiveServices/accounts/deployments/delete",
    "Microsoft.CognitiveServices/accounts/raiPolicies/read",
    "Microsoft.CognitiveServices/accounts/raiPolicies/write",
    "Microsoft.CognitiveServices/accounts/raiPolicies/delete",
)


def _portal_role(
    platform: Platform, name: str, role_id: str, description: str, actions: tuple[str, ...]
) -> Resource:
    """ポータルのリソースグループの中でだけ割り当てられる、操作を列挙したロール。"""
    return Resource(
        title=f"ロール {name}",
        path=role_id,
        api_version=ROLE_DEFINITION_API,
        body={
            "properties": {
                "roleName": name,
                "description": description,
                "type": "CustomRole",
                "assignableScopes": [naming.portal(platform).resource_group_id],
                "permissions": [
                    {
                        "actions": list(actions),
                        "notActions": [],
                        "dataActions": [],
                        "notDataActions": [],
                    }
                ],
            }
        },
    )


def agent_projects_role(platform: Platform) -> Resource:
    """払い出しのスタックに与える。組み込みロール（Foundry Project Manager）は、モデルの呼び出しや
    ロールの割り当てもできて広すぎる。"""
    portal = naming.portal(platform)
    return _portal_role(
        platform,
        portal.agent_projects_role_name,
        portal.agent_projects_role_id,
        "エージェントのプロジェクトと、その接続を作る・消す操作だけを持つ。",
        AGENT_PROJECT_ACTIONS,
    )


def agent_models_role(platform: Platform) -> Resource:
    """ポータルのスタックに与える。組み込みロール（Foundry Account Owner）は、リソースの設定の変更や
    ロールの割り当てもできて広すぎる。"""
    portal = naming.portal(platform)
    return _portal_role(
        platform,
        portal.agent_models_role_name,
        portal.agent_models_role_id,
        "エージェントのモデルとコンテンツフィルターを置く・消す操作だけを持つ。",
        AGENT_MODEL_ACTIONS,
    )


def portal_hostname(platform: Platform, environment: Mapping[str, Any]) -> str:
    """ポータルのホスト名。アプリの名前と、環境ごとに決まるドメインから決まる。"""
    return f"{naming.portal(platform).app_name}.{environment['properties']['defaultDomain']}"


def registration(platform: Platform, hostname: str) -> dict[str, Any]:
    """ポータルのサインイン用のアプリ登録の、あるべき内容。シークレットは持たない。"""
    return {
        "displayName": f"{platform.root_display_name} ポータル",
        # このテナントの人だけがサインインできる。
        "signInAudience": "AzureADMyOrg",
        "web": {
            "homePageUrl": f"https://{hostname}",
            "redirectUris": [f"https://{hostname}/.auth/login/aad/callback"],
            # サインインの結果を、ID トークンで受け取る。アクセストークンは受け取らない。
            "implicitGrantSettings": {
                "enableIdTokenIssuance": True,
                "enableAccessTokenIssuance": False,
            },
        },
        "api": {"requestedAccessTokenVersion": 2},
        "appRoles": [
            {
                "id": ADMIN_ROLE_ID,
                "value": ADMIN_ROLE,
                "displayName": "基盤管理者",
                "description": "申請の承認、基盤のデプロイと削除、基盤の設定の変更ができる。",
                # 人にだけ割り当てられる。アプリ（CI 用の ID など）は、基盤管理者になれない。
                "allowedMemberTypes": ["User"],
                "isEnabled": True,
            }
        ],
    }


def entra_logs_setting(
    platform: Platform, categories: Sequence[str], *, sentinel: bool = False
) -> Resource:
    """Entra ID のログを、ワークスペースへ送る診断設定（テナント全体に、送り先ごとに 1 つ）。

    送り先は、運用ログのワークスペース。`sentinel` なら、Microsoft Sentinel のワークスペース。
    """
    resources = naming.platform_resources(platform)
    settings = resources["subscription_settings"]
    if sentinel:
        name = settings["sentinel_setting_name"]
        workspace = resources["sentinel_workspace_id"]
        title = "Entra ID のログを、Sentinel のワークスペースへ送る診断設定"
    else:
        name = settings["activity_log_setting_name"]
        workspace = resources["log_analytics_workspace_id"]
        title = "Entra ID のログを、運用ログのワークスペースへ送る診断設定"
    return Resource(
        title=title,
        path=f"{ENTRA_DIAGNOSTICS}/{name}",
        api_version=ENTRA_DIAGNOSTICS_API,
        body={
            "properties": {
                "workspaceId": workspace,
                "logs": [{"category": category, "enabled": True} for category in categories],
            }
        },
    )


def identity(platform: Platform, name: str) -> Resource:
    return Resource(
        title=f"CI 用の ID {naming.cicd_identity_name(platform, name)}",
        path=naming.cicd_identity_id(platform, name),
        api_version=IDENTITY_API,
        body={"location": naming.control_plane(platform).location, "tags": tags(platform)},
    )


def federated_credential(platform: Platform, name: str) -> Resource:
    """GitHub Actions への信頼。

    読み取りだけの ID は、このリポジトリの、同じ名前の環境で動くジョブを信頼する（PR からも使う）。
    変更用の ID は、さらに、`main` の内容で動く apply のジョブだけに絞る。
    """
    if name == naming.READ_ONLY_IDENTITY:
        trusted: dict[str, Any] = {"subject": naming.oidc_subject(platform, name)}
    else:
        expression = {"languageVersion": 1, "value": naming.oidc_main_only(platform, name)}
        trusted = {"claimsMatchingExpression": expression}
    return Resource(
        title=f"GitHub Actions の環境 {name} への信頼",
        path=f"{naming.cicd_identity_id(platform, name)}/federatedIdentityCredentials/github",
        api_version=FEDERATED_CREDENTIAL_API,
        body={
            "properties": {
                "issuer": naming.GITHUB_OIDC_ISSUER,
                "audiences": [naming.ENTRA_TOKEN_EXCHANGE_AUDIENCE],
                **trusted,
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
        # bootstrap: 常設部分のサブスクリプションの予算を作る（基盤を削除しても残す）。
        RoleAssignment(
            "bootstrap",
            f"/subscriptions/{control.subscription_id}",
            roles.COST_MANAGEMENT_CONTRIBUTOR,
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
    elif _lists_of_mappings(desired, actual):
        # 並びと数が同じなら、要素ごとに、書いた項目だけを比べる（Azure が足した項目は見ない）。
        for index, (wanted, found) in enumerate(zip(desired, actual, strict=True)):
            yield from differences(wanted, found, f"{path}[{index}]")
    elif not _same(path, desired, actual):
        yield f"{path}: {actual!r} → {desired!r}"


def _lists_of_mappings(desired: Any, actual: Any) -> bool:
    return (
        isinstance(desired, list)
        and isinstance(actual, list)
        and len(desired) == len(actual)
        and all(isinstance(item, Mapping) for item in (*desired, *actual))
    )


def _same(path: str, desired: Any, actual: Any) -> bool:
    if isinstance(desired, str) and isinstance(actual, str):
        if path == "location":
            # Azure は、表示名（Japan East）で返すことがある。
            return desired.replace(" ", "").lower() == actual.replace(" ", "").lower()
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
    def __init__(
        self,
        arm: ArmWriter,
        graph: GraphClient,
        *,
        apply: bool,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._arm = arm
        self._graph = graph
        self._apply = apply
        self._sleep = sleep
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

    def group_provider(self, group_id: str, namespace: str) -> None:
        """管理グループへの、リソースプロバイダーの登録。

        登録の状態を読む方法がないので、apply のたびに頼む。何度頼んでも、結果は同じ。
        """
        path = f"{naming.management_group_resource_id(group_id)}/providers/{namespace}"
        title = f"管理グループ {group_id} への、リソースプロバイダー {namespace} の登録"
        self.result.changes.append(Change(ALWAYS, title, path))
        if self._apply:
            self._arm.post(f"{path}/register", MANAGEMENT_GROUP_API)

    def ensure(self, resource: Resource) -> dict[str, Any] | None:
        """リソースをあるべき姿にする。今の状態（plan で、まだなければ None）を返す。"""
        current = self._arm.get_or_none(resource.path, resource.api_version)
        found = () if current is None else tuple(differences(resource.body, current))
        action = CREATE if current is None else UPDATE if found else NONE
        self.result.changes.append(Change(action, resource.title, resource.path, found))
        if action != NONE and self._apply:
            current = self._arm.put(resource.path, resource.api_version, dict(resource.body))
        return current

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

    def remove_default_benchmark(self, subscription_id: str) -> None:
        """Defender for Cloud が自動で割り当てた MCSB（SecurityCenterBuiltIn）が残っていれば消す。

        基盤の MCSB は、最上位の管理グループに割り当てる。階層に入る前から Defender for Cloud を
        使っていたサブスクリプションには、自動の割り当てが残り、同じ推奨事項を二重に評価する。
        管理グループに割り当てがあれば作り直されない（実環境で確かめた）ので、
        ここで 1 回消せば足りる。
        CI 用の ID には、割り当てを消す権限（権限の管理）を与えないので、種まきで消す。
        払い出したサブスクリプションでは、払い出しのスタックが消す。
        """
        path = (
            f"/subscriptions/{subscription_id}/providers/Microsoft.Authorization"
            f"/policyAssignments/{DEFAULT_BENCHMARK}"
        )
        title = f"自動で割り当てられた MCSB（{DEFAULT_BENCHMARK}）: {subscription_id}"
        found = self._arm.get_or_none(path, POLICY_ASSIGNMENT_API) is not None
        self.result.changes.append(Change(DELETE if found else NONE, title, path))
        if found and self._apply:
            self._arm.delete(path, POLICY_ASSIGNMENT_API)

    def agents(self, platform: Platform) -> None:
        """エージェントの置き場所と、共通と基盤管理者用のプロジェクト（ADR-0036）。

        - 共通（shared）: サブスクリプションを選ばない相談。ID にロールを付けない
          （Azure の資源を読めない）
        - 基盤管理者用（admin）: 調査。ID に、本番の階層の最上位の管理グループの閲覧者を付ける
        払い出しごとのプロジェクトは、払い出しのスタックが作る。
        """
        self.service_principal(ARM_MCP_APP_ID, "ARM MCP サーバーのサービスプリンシパル")
        self.ensure(agent_projects_role(platform))
        self.ensure(agent_models_role(platform))
        if self.ensure(foundry(platform)) is None:
            for name in (naming.SHARED_PROJECT, naming.ADMIN_PROJECT):
                self.pending(f"エージェントのプロジェクト {name} と、ARM MCP サーバーへの接続")
            self.pending("admin のプロジェクトの ID に Reader: 最上位の管理グループ")
            return
        projects = {
            naming.SHARED_PROJECT: "サブスクリプションを選ばない相談。Azure の資源は読めない。",
            naming.ADMIN_PROJECT: "基盤管理者の調査。本番の階層の全体を読める。",
        }
        for name, description in projects.items():
            resource = agent_project(platform, name, description)
            current = self.ensure(resource)
            if current is None:
                self.pending(f"ARM MCP サーバーへの接続: {name}")
                continue
            self.ensure(arm_mcp_connection(resource.path))
            if name != naming.ADMIN_PROJECT:
                continue
            root = naming.management_group_resource_id(
                naming.management_group_ids(platform)["root"]
            )
            assignment = RoleAssignment(f"{name} のプロジェクトの ID", root, roles.READER)
            self.ensure(role_assignment(assignment, current["identity"]["principalId"]))

    def service_principal(self, app_id: str, title: str) -> None:
        """Microsoft のアプリの、テナントの中での実体。なければ作る。"""
        path = f"/servicePrincipals(appId='{app_id}')"
        found = self._graph.get_or_none(path) is not None
        self.result.changes.append(Change(NONE if found else CREATE, title, path))
        if not found and self._apply:
            self._graph.post("/servicePrincipals", {"appId": app_id})

    def graph_permissions(
        self, name: str, principal_id: str | None, permissions: Sequence[str], *, deployed: bool
    ) -> None:
        """ID に、Microsoft Graph の権限（アプリケーションの権限）を与える。

        ほかの Graph の権限は外す。

        `principal_id` が None なら、ID がまだない。
        `deployed` が False なら、その ID は最初のデプロイで作る（それまでは与えられない）。
        """
        title = f"{name} に Microsoft Graph の権限: {', '.join(permissions)}"
        if principal_id is None:
            if deployed:
                self.pending(title)
            else:
                self.result.changes.append(Change(AFTER_DEPLOY, title, ""))
            return
        graph = self._graph.get(
            f"/servicePrincipals(appId='{MICROSOFT_GRAPH_APP_ID}')", **{"$select": "id,appRoles"}
        )
        role_ids = {role["value"]: role["id"] for role in graph["appRoles"]}
        names = {role_id: value for value, role_id in role_ids.items()}
        path = f"/servicePrincipals/{principal_id}/appRoleAssignments"
        held = {
            item["appRoleId"]: item["id"]
            for item in self._wait_for(path)
            if item["resourceId"] == graph["id"]
        }
        missing = [permission for permission in permissions if role_ids[permission] not in held]
        extra = {
            role_id: item for role_id, item in held.items() if names.get(role_id) not in permissions
        }
        found = tuple(
            [f"足す: {permission}" for permission in missing]
            + [f"外す: {names.get(role_id, role_id)}" for role_id in extra]
        )
        action = CREATE if not held else UPDATE if found else NONE
        self.result.changes.append(Change(action, title, path, found))
        if not self._apply:
            return
        for permission in missing:
            body = {"principalId": principal_id, "resourceId": graph["id"]}
            self._graph.post(path, {**body, "appRoleId": role_ids[permission]})
        for item in extra.values():
            self._graph.delete(f"{path}/{item}")

    def _wait_for(self, path: str) -> list[dict[str, Any]]:
        """作ったばかりの ID のサービスプリンシパルが、Graph から見えるまで待って、一覧を読む。"""
        for _ in range(GRAPH_WAIT_TRIES - 1):
            try:
                return self._graph.list(path)
            except GraphError as error:
                if error.status_code != 404:
                    raise
                self._sleep(GRAPH_WAIT_SECONDS)
        return self._graph.list(path)

    def tenant_defaults(self) -> None:
        """テナントの既定の利用者の権限。グループ、アプリの登録、テナント、ブループリントを作らせない。

        ゲストも招待させない。
        """
        title = "テナントの既定の利用者の権限（作成できるものと、ゲストの招待）"
        current = self._graph.get(AUTHORIZATION_POLICY_PATH)
        found = tuple(differences(AUTHORIZATION_POLICY, current))
        self.result.changes.append(
            Change(UPDATE if found else NONE, title, AUTHORIZATION_POLICY_PATH, found)
        )
        if found and self._apply:
            self._graph.patch(AUTHORIZATION_POLICY_PATH, AUTHORIZATION_POLICY)

    def pending(self, title: str) -> None:
        """前のリソースがまだないので、中身を決められないもの。plan でだけ起こる。"""
        self.result.changes.append(Change(PENDING, title, ""))

    def entra_logs(self, platform: Platform, categories: Sequence[str]) -> None:
        """Entra ID のログを、運用ログのワークスペースへ送る。

        Microsoft Sentinel（切り替え項目 sentinel）が有効なら、Sentinel のワークスペースへも送る。
        無効なら、Sentinel のワークスペースへ送る設定を消す（ワークスペースは、デプロイで消える）。
        """
        self._entra_logs_to(entra_logs_setting(platform, categories))
        sentinel = entra_logs_setting(platform, categories, sentinel=True)
        if platform.toggles.get("sentinel"):
            self._entra_logs_to(sentinel)
        elif self._arm.get_or_none(sentinel.path, sentinel.api_version) is not None:
            self.result.changes.append(Change(DELETE, sentinel.title, sentinel.path))
            if self._apply:
                self._arm.delete(sentinel.path, sentinel.api_version)

    def _entra_logs_to(self, resource: Resource) -> None:
        """Entra ID のログを、1 つのワークスペースへ送る。

        送り先のワークスペースがないと、Azure は診断設定を作らせない（実環境で確かめた）。
        ワークスペースは最初のデプロイで作るので、それまでは作らずに、デプロイの後の実行を促す。
        Entra ID からこのワークスペースへの送信は、この設定 1 つにまとめる。同じワークスペースへ
        送る、ほかの設定（手で作ったものなど）は消す。送る種類は config/logging.yaml で決める。
        基盤を削除しても残す（テナント全体の設定で、パイプラインの ID には変えられない）。
        """
        workspace = resource.body["properties"]["workspaceId"]
        categories = [log["category"] for log in resource.body["properties"]["logs"]]
        if self._arm.get_or_none(workspace, WORKSPACE_API) is None:
            self.result.changes.append(Change(AFTER_DEPLOY, resource.title, resource.path))
            return
        removed: list[str] = []
        for other in self._arm.list(ENTRA_DIAGNOSTICS, ENTRA_DIAGNOSTICS_API):
            path = f"{ENTRA_DIAGNOSTICS}/{other['name']}"
            sends_here = str(other["properties"].get("workspaceId") or "").lower()
            if path.lower() == resource.path.lower() or sends_here != workspace.lower():
                continue
            title = f"同じワークスペースへ送る、ほかの Entra ID の診断設定: {other['name']}"
            self.result.changes.append(Change(DELETE, title, path))
            if self._apply:
                self._arm.delete(path, ENTRA_DIAGNOSTICS_API)
                removed.append(path)
        current = self._arm.get_or_none(resource.path, resource.api_version)
        found: list[str] = []
        if current is not None:
            # Azure は、送らない種類も enabled: false で返す。送る種類の集まりで比べる。
            properties = current["properties"]
            sent = sorted(log["category"] for log in properties.get("logs", []) if log["enabled"])
            now = str(properties.get("workspaceId") or "")
            if now.lower() != workspace.lower():
                found.append(f"workspaceId: {now!r} → {workspace!r}")
            if sent != sorted(categories):
                found.append(f"logs: {sent!r} → {sorted(categories)!r}")
        action = CREATE if current is None else UPDATE if found else NONE
        self.result.changes.append(Change(action, resource.title, resource.path, tuple(found)))
        if action != NONE and self._apply:

            def busy(error: ArmError) -> bool:
                # 消した設定が送り先を使っている、と Azure が断る（409）。1 回の削除では
                # 消えきらず、何度か消すと消えた（2026-12-19、実環境）。断られている間は、
                # 消し直してから、やり直す。
                if error.status_code != 409 or "Data sink" not in error.message:
                    return False
                for path in removed:
                    self._arm.delete(path, ENTRA_DIAGNOSTICS_API)
                return True

            self._arm.put_when_free(
                resource.path, resource.api_version, dict(resource.body), busy=busy
            )

    def sign_in(self, platform: Platform, hostname: str | None) -> None:
        """ポータルのサインイン用のアプリ登録と、その使い始めに要るもの。

        - アプリ登録と、テナントの中での実体（エンタープライズ アプリケーション）
        - 種まきを実行した人への、基盤管理者のアプリロールの割り当て
        - サインインに要るアクセス許可への、テナント全体の同意。利用者が、最初のサインインで
          同意を求められないようにする（利用者の同意を禁じているテナントでも、サインインできる）
        """
        titles = (
            "ポータルのサインイン用のアプリ登録",
            "エンタープライズ アプリケーション（アプリ登録の、テナントの中での実体）",
            "種まきを実行した人への、基盤管理者のアプリロールの割り当て",
            "サインインに要るアクセス許可への、テナント全体の同意",
        )
        if hostname is None:
            for title in titles:
                self.pending(title)
            return

        app_path = f"/applications(uniqueName='{naming.portal(platform).registration_name}')"
        desired = registration(platform, hostname)
        application = self._graph.get_or_none(app_path)
        found = () if application is None else tuple(differences(desired, application))
        action = CREATE if application is None else UPDATE if found else NONE
        self.result.changes.append(Change(action, titles[0], app_path, found))
        if action != NONE and self._apply:
            self._graph.upsert(app_path, desired)
            application = self._graph.get(app_path)
        if application is None:
            for title in titles[1:]:
                self.pending(title)
            return
        self.result.portal_client_id = application["appId"]
        self.result.portal_hostname = hostname

        principal_path = f"/servicePrincipals(appId='{application['appId']}')"
        principal = self._graph.get_or_none(principal_path)
        self.result.changes.append(
            Change(CREATE if principal is None else NONE, titles[1], principal_path)
        )
        if principal is None and self._apply:
            # このタグがあると、Azure ポータルの「エンタープライズ アプリケーション」の一覧に出る。
            self._graph.upsert(
                principal_path, {"tags": ["WindowsAzureActiveDirectoryIntegratedApp"]}
            )
            principal = self._graph.get(principal_path)
        if principal is None:
            for title in titles[2:]:
                self.pending(title)
            return

        me = self._graph.get("/me", **{"$select": "id"})["id"]
        assigned_path = f"/servicePrincipals/{principal['id']}/appRoleAssignedTo"
        assigned = any(
            item["principalId"] == me and item["appRoleId"] == ADMIN_ROLE_ID
            for item in self._graph.list(assigned_path)
        )
        self.result.changes.append(Change(NONE if assigned else CREATE, titles[2], assigned_path))
        if not assigned and self._apply:
            self._graph.post(
                assigned_path,
                {"principalId": me, "resourceId": principal["id"], "appRoleId": ADMIN_ROLE_ID},
            )

        graph_id = self._graph.get(
            f"/servicePrincipals(appId='{MICROSOFT_GRAPH_APP_ID}')", **{"$select": "id"}
        )["id"]
        grants = self._graph.list(
            "/oauth2PermissionGrants",
            **{
                "$filter": f"clientId eq '{principal['id']}' and resourceId eq '{graph_id}' "
                "and consentType eq 'AllPrincipals'"
            },
        )
        consent = {
            "clientId": principal["id"],
            "resourceId": graph_id,
            "consentType": "AllPrincipals",
            "scope": SIGN_IN_SCOPES,
        }
        if not grants:
            self.result.changes.append(Change(CREATE, titles[3], "/oauth2PermissionGrants"))
            if self._apply:
                self._graph.post("/oauth2PermissionGrants", consent)
            return
        wanted = set(SIGN_IN_SCOPES.split())
        held = set(str(grants[0].get("scope", "")).split())
        grant_path = f"/oauth2PermissionGrants/{grants[0]['id']}"
        found = (f"scope: {' '.join(sorted(wanted - held))} を足す",) if wanted - held else ()
        self.result.changes.append(Change(UPDATE if found else NONE, titles[3], grant_path, found))
        if found and self._apply:
            self._graph.patch(grant_path, {"scope": " ".join(sorted(wanted | held))})


def run(
    platform: Platform,
    arm: ArmWriter,
    graph: GraphClient,
    *,
    apply: bool,
    entra_id_logs: Sequence[str] = (),
    sleep: Callable[[float], None] = time.sleep,
) -> Result:
    """種まきを実行する。`apply` が False なら、読み取りだけで差分を返す。

    `entra_id_logs` は、Entra ID から運用ログのワークスペースへ送るログの種類
    （config/logging.yaml）。空なら、Entra ID の診断設定には触れない。
    """
    seeder = Seeder(arm, graph, apply=apply, sleep=sleep)
    control = naming.control_plane(platform)

    for namespace in PROVIDERS:
        seeder.provider(control.subscription_id, namespace)

    seeder.ensure(resource_group(platform))
    seeder.ensure(storage_account(platform))
    seeder.ensure(blob_service(platform))
    seeder.ensure(state_container(platform, "bootstrap"))
    seeder.ensure(state_protection_definition(platform))
    seeder.ensure(state_protection_assignment(platform))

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
    for namespace in GROUP_PROVIDERS:
        seeder.group_provider(naming.management_group_ids(platform)["root"], namespace)

    inside = seeder.inside(platform)
    for subscription_id in platform.subscriptions.values():
        seeder.place(platform, subscription_id, inside)
        seeder.remove_default_benchmark(subscription_id)

    for assignment in role_assignments(platform):
        if assignment.identity in principal_ids:
            seeder.ensure(role_assignment(assignment, principal_ids[assignment.identity]))
        else:
            role_name = roles.NAMES[assignment.role]
            seeder.pending(
                f"{assignment.identity} に {role_name}: {_short_scope(assignment.scope)}"
            )

    seeder.ensure(portal_resource_group(platform))
    seeder.ensure(portal_storage_account(platform))
    seeder.ensure(releases_container(platform))
    seeder.ensure(records_table(platform))
    seeder.ensure(portal_protection_assignment(platform))
    seeder.ensure(portal_vault(platform))
    seeder.ensure(portal_signing_role(platform))
    seeder.ensure(portal_mail_role(platform))
    environment = seeder.ensure(portal_environment(platform))
    seeder.sign_in(platform, environment and portal_hostname(platform, environment))
    seeder.agents(platform)

    # Graph の権限。vending とポータルの ID は、最初のデプロイで bootstrap スタックが作る。
    seeder.tenant_defaults()
    for name, permissions in GRAPH_PERMISSIONS.items():
        seeder.graph_permissions(name, principal_ids.get(name), permissions, deployed=True)
    for name, permissions in DEPLOYED_GRAPH_PERMISSIONS.items():
        deployed = arm.get_or_none(naming.cicd_identity_id(platform, name), IDENTITY_API)
        seeder.graph_permissions(
            name, deployed and deployed["properties"]["principalId"], permissions, deployed=False
        )
    portal = arm.get_or_none(naming.portal(platform).identity_id, IDENTITY_API)
    seeder.graph_permissions(
        "ポータルの ID",
        portal and portal["properties"]["principalId"],
        PORTAL_GRAPH_PERMISSIONS,
        deployed=False,
    )
    if entra_id_logs:
        seeder.entra_logs(platform, entra_id_logs)

    return seeder.result


def write_seed_file(config_dir: Path, platform: Platform, result: Result) -> bool:
    """パイプラインとポータルが使う ID とホスト名、常設部分の場所を書く。内容が変わったら True。"""
    path = config_dir / SEED_FILE
    region = platform.primary_region
    content = (
        f'{SEED_FILE_HEADER}\nplan_client_id: "{result.client_ids["plan"]}"\n'
        f'portal_client_id: "{result.portal_client_id}"\n'
        f'portal_hostname: "{result.portal_hostname}"\n'
        f'region: "{region.name}"\n'
        f'region_short_name: "{region.short_name}"\n'
    )
    if path.is_file() and path.read_text(encoding="utf-8") == content:
        return False
    path.write_text(content, encoding="utf-8")
    return True
