"""初期設定アプリを起動する。

    python -m alzsetup           デプロイ先での起動（setup/main.bicep が環境変数を渡す）
    python -m alzsetup --demo    見本のデータで起動する。Azure も GitHub も要らない

環境変数:

    ALZSETUP_TENANT_ID           テナントの ID
    ALZSETUP_CLIENT_ID           サインイン用のアプリ登録
    ALZSETUP_OWNER_ID            使ってよい人（ボタンを押した人）のオブジェクト ID
    ALZSETUP_IDENTITY_CLIENT_ID, ALZSETUP_IDENTITY_PRINCIPAL_ID
                                 このアプリのマネージド ID
    ALZSETUP_RESOURCE_GROUP_ID   このアプリを置いたリソースグループ。終わったら消す
    ALZSETUP_TEMPLATE            ひな形のリポジトリ（<所有者>/<名前>）
    ALZPORTAL_REPO               config/ と schemas/ を持つディレクトリ
    PORT                         待ち受けるポート。省略すると 8000
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import uvicorn
from azure.identity import ManagedIdentityCredential

from alzkit import config
from alzkit.arm import ArmWriter
from alzkit.graph import GraphClient
from alzkit.paths import RepoPaths
from alzsetup import demo
from alzsetup.azure import remove_app
from alzsetup.repository import Hub
from alzsetup.signin import SignIn
from alzsetup.web import Services, create_app

# アプリの登録が、マネージド ID を信頼するときの宛先（setup/main.bicep）。
ASSERTION_SCOPE = "api://AzureADTokenExchange/.default"


def services() -> Services:
    env = os.environ
    # Container Apps が渡す。リビジョンが変わっても、同じ名前。
    url = f"https://{env['CONTAINER_APP_NAME']}.{env['CONTAINER_APP_ENV_DNS_SUFFIX']}"
    tenant_id, client_id = env["ALZSETUP_TENANT_ID"], env["ALZSETUP_CLIENT_ID"]
    own = ManagedIdentityCredential(client_id=env["ALZSETUP_IDENTITY_CLIENT_ID"])
    sign_in = SignIn(
        tenant_id=tenant_id,
        client_id=client_id,
        owner_id=env["ALZSETUP_OWNER_ID"],
        redirect_uri=f"{url}/signin/callback",
        assertion=lambda: own.get_token(ASSERTION_SCOPE).token,
    )
    graph = GraphClient(sign_in)

    def connect() -> ArmWriter:
        sign_in.forget_tokens()
        return ArmWriter(sign_in)

    def remove_self() -> None:
        remove_app(connect(), graph, client_id, env["ALZSETUP_RESOURCE_GROUP_ID"])

    return Services(
        sign_in=sign_in,
        hub=Hub(url),
        tenant_id=tenant_id,
        template=env["ALZSETUP_TEMPLATE"],
        static_dir=Path(__file__).parent / "static",
        connect=connect,
        graph=graph,
        own_credential=own,
        own_principal_id=env["ALZSETUP_IDENTITY_PRINCIPAL_ID"],
        base=config.load(RepoPaths(Path(env["ALZPORTAL_REPO"])).config),
        remove_self=remove_self,
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="alzsetup", description="初期設定アプリ")
    parser.add_argument("--demo", action="store_true", help="見本のデータで起動する")
    args = parser.parse_args()
    port = int(os.environ.get("PORT", "8000"))
    app = demo.create(f"http://127.0.0.1:{port}") if args.demo else create_app(services())
    # 手元の見本は、この機械からだけ使える。デプロイ先では、Container Apps が前に立つ。
    host = "127.0.0.1" if args.demo else "0.0.0.0"
    uvicorn.run(app, host=host, port=port, log_level="info", proxy_headers=False)


if __name__ == "__main__":
    main()
