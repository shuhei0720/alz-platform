"""Azure の資格情報。

- GitHub Actions では、OIDC トークンをマネージド ID のトークンに交換する。シークレットは使わない。
  どの ID になるかは環境変数 `AZURE_CLIENT_ID` で決まる。
- 手元では `az login` のサインインを使う。
"""

from __future__ import annotations

import os
from collections.abc import Mapping

import httpx

from alzkit.arm import TokenCredential
from alzkit.naming import ENTRA_TOKEN_EXCHANGE_AUDIENCE


def github_oidc_token(
    environ: Mapping[str, str], *, transport: httpx.BaseTransport | None = None
) -> str:
    """実行中のジョブの OIDC トークンを GitHub から受け取る。"""
    # GitHub が渡す URL には、すでに問い合わせ文字列がある。それを残して audience を足す。
    url = httpx.URL(environ["ACTIONS_ID_TOKEN_REQUEST_URL"]).copy_merge_params(
        {"audience": ENTRA_TOKEN_EXCHANGE_AUDIENCE}
    )
    with httpx.Client(transport=transport, timeout=30) as http:
        response = http.get(
            url, headers={"Authorization": f"Bearer {environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"}
        )
    response.raise_for_status()
    return response.json()["value"]


def in_github_actions(environ: Mapping[str, str]) -> bool:
    return "ACTIONS_ID_TOKEN_REQUEST_URL" in environ and "AZURE_CLIENT_ID" in environ


def default_credential(tenant_id: str, environ: Mapping[str, str] | None = None) -> TokenCredential:
    environ = os.environ if environ is None else environ
    if in_github_actions(environ):
        from azure.identity import ClientAssertionCredential

        return ClientAssertionCredential(
            tenant_id=tenant_id,
            client_id=environ["AZURE_CLIENT_ID"],
            func=lambda: github_oidc_token(environ),
        )

    from azure.identity import AzureCliCredential

    return AzureCliCredential(tenant_id=tenant_id)
