"""一時的な確認用。トークンの有効期間だけを出す（トークンそのものは出さない）。"""

import base64
import json
import os
import time
import urllib.parse
import urllib.request


def claims(token: str) -> dict:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def show(token: str, label: str) -> None:
    found = claims(token)
    now = time.time()
    start = found.get("iat", found.get("nbf", now))
    total = (found["exp"] - start) / 60
    left = (found["exp"] - now) / 60
    print(f"{label}: 有効期間 {total:.1f} 分、残り {left:.1f} 分")


def github_id_token() -> str:
    request = urllib.request.Request(
        os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=api://AzureADTokenExchange",
        headers={"Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        token = json.load(response)["value"]
    print(f"::add-mask::{token}")
    return token


def azure_access_token(extra: dict) -> dict:
    form = {
        "client_id": os.environ["ARM_CLIENT_ID"],
        "scope": "https://management.azure.com/.default",
        "grant_type": "client_credentials",
        "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "client_assertion": github_id_token(),
        **extra,
    }
    url = f"https://login.microsoftonline.com/{os.environ['ARM_TENANT_ID']}/oauth2/v2.0/token"
    with urllib.request.urlopen(url, urllib.parse.urlencode(form).encode(), timeout=60) as response:
        body = json.load(response)
    print(f"::add-mask::{body['access_token']}")
    return body


print(time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()))
try:
    show(os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"], "GitHub の OIDC トークンを取るための鍵")
except Exception as error:
    print(f"GitHub の OIDC トークンを取るための鍵: JWT として読めない（{type(error).__name__}）")
show(github_id_token(), "GitHub の OIDC トークン")
plain = azure_access_token({})
print(f"Azure のアクセストークン: 有効期間 {plain['expires_in'] / 60:.1f} 分")
capable = {"claims": json.dumps({"access_token": {"xms_cc": {"values": ["cp1"]}}})}
continuous = azure_access_token(capable)
minutes = continuous["expires_in"] / 60
print(f"Azure のアクセストークン（CAE に対応と伝えたとき）: 有効期間 {minutes:.1f} 分")
