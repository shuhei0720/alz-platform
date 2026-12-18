"""パイプライン（GitHub Actions）が使う小さな道具。

ワークフローに設定値や命名規則を重ねて書かずに済むよう、config/ から値を作って渡す。
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx

from alzkit import config, naming
from alzkit.arm import ArmClient, TokenCredential
from alzkit.config import Platform

IDENTITY_API = "2024-11-30"
STATE_KEY = "terraform.tfstate"
STORAGE_SCOPE = "https://storage.azure.com/.default"
STORAGE_API_VERSION = "2023-11-03"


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
        "key": STATE_KEY,
    }
    return "".join(f'{key} = "{value}"\n' for key, value in settings.items())


def _state(
    platform: Platform,
    credential: TokenCredential,
    stack: str,
    method: str,
    transport: httpx.BaseTransport | None,
) -> httpx.Response | None:
    """スタックの state のファイルを読む。なければ None。"""
    control = naming.control_plane(platform)
    url = (
        f"https://{control.state_storage_account_name}.blob.core.windows.net/"
        f"{naming.state_container(stack)}/{STATE_KEY}"
    )
    headers = {
        "Authorization": f"Bearer {credential.get_token(STORAGE_SCOPE).token}",
        "x-ms-version": STORAGE_API_VERSION,
    }
    with httpx.Client(transport=transport, timeout=30) as http:
        response = http.request(method, url, headers=headers)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response


def state_exists(
    platform: Platform,
    credential: TokenCredential,
    stack: str,
    *,
    transport: httpx.BaseTransport | None = None,
) -> bool:
    """スタックの state が、もう置かれているか。

    state がないとき、`terraform init` は空の state を書き込もうとする。読み取り専用の ID では
    失敗するので、plan のジョブは先にこれで確かめ、なければ空の状態から plan を作る。
    """
    return _state(platform, credential, stack, "HEAD", transport) is not None


def deployed(
    platform: Platform,
    credential: TokenCredential,
    stack: str,
    *,
    transport: httpx.BaseTransport | None = None,
) -> bool:
    """スタックがデプロイ済みか（state にリソースがあるか）。削除の後は、空の state が残る。"""
    response = _state(platform, credential, stack, "GET", transport)
    return response is not None and bool(response.json().get("resources"))


class Refused(Exception):
    """パイプラインが、その操作を受け付けない。"""


MAIN_REF = "refs/heads/main"


def landing_zone_mode(
    platform: Platform,
    *,
    event: str,
    ref: str,
    action: str,
    confirm: str,
    deployed: Callable[[], bool],
) -> str:
    """基盤のパイプラインが、今回の実行で何をするか（plan、apply、destroy）。

    - PR: plan
    - main へのマージと、毎日の定期実行: 基盤がデプロイ済みなら apply、なければ plan。
      デプロイ済みの基盤には、新しく足したスタックも、ここでデプロイされる
    - 手動: plan、deploy（apply）、destroy

    どれも、すべてのスタックが対象。apply と削除は main からだけ。
    削除は、最上位の管理グループ ID の入力が合っているときだけ。
    `deployed` は、基盤がデプロイ済みかを Azure に問い合わせる。要るときだけ呼ぶ。
    """
    if event in ("push", "schedule"):
        mode = "apply" if deployed() else "plan"
    elif event == "workflow_dispatch" and action == "deploy":
        mode = "apply"
    elif event == "workflow_dispatch" and action == "destroy":
        mode = "destroy"
    else:
        mode = "plan"

    if mode != "plan" and ref != MAIN_REF:
        raise Refused(f"デプロイと削除は main からだけ実行できます（今のブランチ: {ref}）")
    if mode == "destroy" and confirm.strip() != platform.root_id:
        raise Refused(
            "基盤を削除するには、confirm に最上位の管理グループ ID"
            "（config/platform.yaml の root_id）を入力してください"
        )
    return mode
