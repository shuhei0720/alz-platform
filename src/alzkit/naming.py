"""命名規則。スタック間の値の受け渡しは、ここで組み立てた名前と ID で行う。

Terraform の modules/config と同じ規則（tests/unit/test_terraform_parity.py が一致を確認する）。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from alzkit.config import Platform

GITHUB_OIDC_ISSUER = "https://token.actions.githubusercontent.com"
ENTRA_TOKEN_EXCHANGE_AUDIENCE = "api://AzureADTokenExchange"


@dataclass(frozen=True)
class ControlPlane:
    """常設部分（ポータル、state、CI 用の ID）の置き場所と、そこに置くリソースの名前。"""

    subscription_id: str
    location: str
    resource_group_name: str
    resource_group_id: str
    state_storage_account_name: str
    state_storage_account_id: str
    cicd_identity_id_prefix: str


def control_plane(platform: Platform) -> ControlPlane:
    subscription_id = platform.control_plane_subscription_id
    resource_group_name = f"rg-{platform.root_id}-control-{platform.primary_region.short_name}"
    resource_group_id = f"/subscriptions/{subscription_id}/resourceGroups/{resource_group_name}"
    # ストレージアカウント名は全世界で一意にする必要がある。サブスクリプション ID から決める。
    suffix = hashlib.sha256(subscription_id.encode()).hexdigest()[:8]
    state_storage_account_name = f"st{platform.root_id}tf{suffix}"
    return ControlPlane(
        subscription_id=subscription_id,
        location=platform.primary_region.name,
        resource_group_name=resource_group_name,
        resource_group_id=resource_group_id,
        state_storage_account_name=state_storage_account_name,
        state_storage_account_id=(
            f"{resource_group_id}/providers/Microsoft.Storage/storageAccounts/"
            f"{state_storage_account_name}"
        ),
        cicd_identity_id_prefix=(
            f"{resource_group_id}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/"
            f"id-{platform.root_id}-cicd-"
        ),
    )


def cicd_identity_name(platform: Platform, name: str) -> str:
    """CI 用の ID の名前。`name` は GitHub の環境名と同じ（plan、bootstrap など）。"""
    return f"id-{platform.root_id}-cicd-{name}"


def cicd_identity_id(platform: Platform, name: str) -> str:
    return f"{control_plane(platform).cicd_identity_id_prefix}{name}"


def state_container(stack: str) -> str:
    """スタックの state を置くコンテナーの名前。"""
    return f"tfstate-{stack}"


def oidc_subject_prefix(platform: Platform) -> str:
    """GitHub Actions の OIDC トークンの subject のうち、環境名の手前まで。

    2026-07-15 以降に作ったリポジトリは、所有者とリポジトリの ID を含む形式になる。
    名前を取り直した別人のリポジトリが、同じ subject を名乗れないようにするため。
    """
    github = platform.github
    return (
        f"repo:{github.owner}@{github.owner_id}/"
        f"{github.repository}@{github.repository_id}:environment:"
    )


def oidc_subject(platform: Platform, environment: str) -> str:
    return f"{oidc_subject_prefix(platform)}{environment}"


def management_group_ids(platform: Platform) -> dict[str, str]:
    """最上位の管理グループ ID。root は本番の階層、canary は検証用の階層。"""
    return {"root": platform.root_id, "canary": f"{platform.root_id}-canary"}


def management_group_resource_id(management_group_id: str) -> str:
    return f"/providers/Microsoft.Management/managementGroups/{management_group_id}"
