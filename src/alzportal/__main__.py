"""ポータルを起動する。

    python -m alzportal                 デプロイ先での起動。マネージド ID で Azure を読む
    python -m alzportal --demo          見本のデータで起動する。Azure も GitHub も要らない
    python -m alzportal --as <ID>       手元で、az login のサインインで Azure を読む。
                                        <ID> の人（Entra ID のオブジェクト ID）として表示する

置き場所は環境変数で渡す。

    ALZPORTAL_REPO      config/、schemas/、docs/ を持つディレクトリ。省略すると、このリポジトリ
    ALZPORTAL_STATIC    ビルド済みの画面のディレクトリ。省略すると、パッケージの中の static/
    ALZPORTAL_IDENTITY  デプロイ先で使うマネージド ID（リソース ID）
    PORT                待ち受けるポート。省略すると 8000
"""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
from typing import Any

import uvicorn

from alzkit import config
from alzkit.arm import ArmClient
from alzkit.paths import RepoPaths, find_repo_root
from alzportal import demo
from alzportal.app import Services, create_app
from alzportal.auth import Principal, encode_principal
from alzportal.directory import Directory
from alzportal.documents import Library


def build(args: argparse.Namespace) -> Services:
    repo = RepoPaths(Path(os.environ.get("ALZPORTAL_REPO") or find_repo_root()))
    platform = config.load(repo.config)
    static = Path(os.environ.get("ALZPORTAL_STATIC", Path(__file__).parent / "static"))
    static_dir = static if (static / "index.html").is_file() else None
    library = Library(repo)

    if args.demo:
        azure = demo.DemoAzure(platform)
        arm = ArmClient(demo.DemoCredential(), transport=azure.transport())
        directory = Directory(platform, arm, lambda: demo.LANDING_ZONES)
        return Services(
            platform=platform,
            directory=directory,
            library=library,
            static_dir=static_dir,
            principal_header=demo.principal_header,
            demo=demo.Demo(azure, directory.forget),
        )

    def landing_zones() -> dict[str, dict[str, Any]]:
        return config.read_landing_zones(repo.config)

    if args.as_user:
        from azure.identity import AzureCliCredential

        arm = ArmClient(AzureCliCredential(tenant_id=platform.tenant_id))
        header = encode_principal(Principal(args.as_user, "手元での確認", "", args.admin))
        return Services(
            platform=platform,
            directory=Directory(platform, arm, landing_zones),
            library=library,
            static_dir=static_dir,
            principal_header=lambda request: header,
        )

    from azure.identity import ManagedIdentityCredential

    # ID は、リソース ID で指定する。命名規則から決まるので、Terraform は ID を読みに行かずに済む。
    identity = {"resource_id": os.environ["ALZPORTAL_IDENTITY"]}
    arm = ArmClient(ManagedIdentityCredential(identity_config=identity))
    return Services(
        platform=platform,
        directory=Directory(platform, arm, landing_zones),
        library=library,
        static_dir=static_dir,
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="alzportal", description="セルフサービスポータル")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="見本のデータで起動する")
    mode.add_argument("--as", dest="as_user", metavar="ID", help="手元で、この人として表示する")
    parser.add_argument("--admin", action="store_true", help="--as の人を、基盤管理者として扱う")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    host = "127.0.0.1" if args.demo or args.as_user else "0.0.0.0"
    uvicorn.run(
        create_app(build(args)),
        host=host,
        port=int(os.environ.get("PORT", "8000")),
        # 接続してきた相手のアドレスを、そのまま見る（auth.py の from_sign_in が使う）。
        # 転送元を書いたヘッダーで置き換えない。
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
