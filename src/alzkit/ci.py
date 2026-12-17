"""パイプライン（GitHub Actions）が使う小さな道具。

ワークフローに設定値や命名規則を重ねて書かずに済むよう、config/ から値を作って渡す。
"""

from __future__ import annotations

from pathlib import Path

from alzkit import config, naming
from alzkit.arm import ArmClient
from alzkit.config import Platform

IDENTITY_API = "2023-01-31"


class SeedMissing(Exception):
    def __init__(self) -> None:
        super().__init__(
            "config/seed.yaml がありません。先に種まき（uv run alzkit seed apply）を実行し、"
            "できたファイルをコミットしてください"
        )


def environment(platform: Platform, client_id: str) -> dict[str, str]:
    """Terraform と実環境テストが Azure にサインインするための環境変数。

    シークレットは含まない。サインインには、GitHub がジョブに発行する OIDC トークンを使う。
    """
    return {
        "ARM_TENANT_ID": platform.tenant_id,
        "ARM_SUBSCRIPTION_ID": platform.control_plane_subscription_id,
        "ARM_CLIENT_ID": client_id,
        "ARM_USE_OIDC": "true",
        # state の読み書きも Entra ID で認証する（ストレージのアクセスキーは無効にしてある）。
        "ARM_USE_AZUREAD": "true",
        # 実環境テスト（alzkit.credential）が読む。
        "AZURE_TENANT_ID": platform.tenant_id,
        "AZURE_CLIENT_ID": client_id,
    }


def plan_client_id(config_dir: Path) -> str:
    client_id = config.load_plan_client_id(config_dir)
    if client_id is None:
        raise SeedMissing
    return client_id


def lookup_client_id(platform: Platform, arm: ArmClient, identity: str) -> str:
    """CI 用の ID のクライアント ID を Azure から読む。名前は命名規則から決まる。"""
    resource = arm.get(naming.cicd_identity_id(platform, identity), IDENTITY_API)
    return resource["properties"]["clientId"]


def backend_config(platform: Platform, stack: str) -> str:
    """`terraform init -backend-config=<ファイル>` に渡す、state の置き場所。"""
    control = naming.control_plane(platform)
    settings = {
        "storage_account_name": control.state_storage_account_name,
        "container_name": naming.state_container(stack),
        "key": "terraform.tfstate",
    }
    return "".join(f'{key} = "{value}"\n' for key, value in settings.items())
