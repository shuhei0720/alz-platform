"""サインインした人。

サインインは Container Apps の組み込み認証が行う。アプリには、認証済みの人の情報が
`X-MS-CLIENT-PRINCIPAL` ヘッダー（JSON を Base64 にしたもの）で届く。外からこのヘッダーを付けても、
組み込み認証が取り除く。
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from alzkit import naming
from alzkit.arm import ArmClient, ArmError
from alzkit.config import Platform

log = logging.getLogger("alzportal")

PRINCIPAL_HEADER = "x-ms-client-principal"
ADMIN_ROLE = "admin"

# 組み込み認証は、クレームの名前を長い形式に置き換えることがある。両方を受け付ける。
OBJECT_ID_CLAIMS = ("http://schemas.microsoft.com/identity/claims/objectidentifier", "oid")
NAME_CLAIMS = ("name", "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name")
EMAIL_CLAIMS = (
    "preferred_username",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/upn",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress",
)
ROLE_CLAIMS = ("roles", "http://schemas.microsoft.com/ws/2008/06/identity/claims/role")
# オブジェクト ID は、Azure への問い合わせの条件に入れる。GUID の形のものだけを通す。
OBJECT_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


@dataclass(frozen=True)
class Principal:
    object_id: str
    name: str
    email: str
    admin: bool
    """基盤管理者か（アプリ登録のアプリロール `admin`）。"""


class NotSignedIn(Exception):
    """認証済みの人の情報がない、または読めない。"""


def parse_principal(header: str | None) -> Principal:
    if not header:
        raise NotSignedIn("サインインの情報がありません")
    try:
        data = json.loads(base64.b64decode(header, validate=True))
        claims: dict[str, list[str]] = {}
        for claim in data["claims"]:
            claims.setdefault(str(claim["typ"]), []).append(str(claim["val"]))
    except (binascii.Error, ValueError, KeyError, TypeError) as error:
        raise NotSignedIn("サインインの情報を読めません") from error

    object_id = _first(claims, OBJECT_ID_CLAIMS).lower()
    if not OBJECT_ID.fullmatch(object_id):
        raise NotSignedIn("サインインの情報に、オブジェクト ID がありません")
    roles = {role for name in ROLE_CLAIMS for role in claims.get(name, [])}
    email = _first(claims, EMAIL_CLAIMS)
    return Principal(
        object_id=object_id,
        name=_first(claims, NAME_CLAIMS) or email or object_id,
        email=email,
        admin=ADMIN_ROLE in roles,
    )


def encode_principal(principal: Principal) -> str:
    """`parse_principal` が読める形にする。見本のデータでの起動とテストが使う。"""
    claims = [
        {"typ": OBJECT_ID_CLAIMS[0], "val": principal.object_id},
        {"typ": "name", "val": principal.name},
        {"typ": "preferred_username", "val": principal.email},
    ]
    if principal.admin:
        claims.append({"typ": "roles", "val": ADMIN_ROLE})
    data = {"auth_typ": "aad", "claims": claims, "name_typ": "name", "role_typ": "roles"}
    return base64.b64encode(json.dumps(data).encode()).decode()


def _first(claims: dict[str, list[str]], names: tuple[str, ...]) -> str:
    for name in names:
        if claims.get(name):
            return claims[name][0]
    return ""


AUTH_CONFIG_API = "2026-07-01"
# 確かめた結果を覚えておく秒数。有効でなければ、すぐに確かめ直す。
CONFIRMED_FOR = 60
RECHECK_AFTER = 10


class SignInGuard:
    """組み込み認証が、サインインしていないリクエストを止めているかを、Azure から読んで確かめる。

    アプリは、組み込み認証が付けるヘッダーを信じて、だれであるかを決める。組み込み認証が無効だと、
    外から同じヘッダーを付けて、別の人になりすませる。設定がまだないとき（最初のデプロイの途中）、
    適用に失敗したとき、だれかが無効にしたときに、アプリが応えないようにする。
    """

    def __init__(
        self, platform: Platform, arm: ArmClient, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._path = f"{naming.portal(platform).app_id}/authConfigs/current"
        self._arm = arm
        self._clock = clock
        self._enforced = False
        self._until: float | None = None

    def enforced(self) -> bool:
        now = self._clock()
        if self._until is None or now >= self._until:
            self._enforced = self._read()
            self._until = now + (CONFIRMED_FOR if self._enforced else RECHECK_AFTER)
        return self._enforced

    def _read(self) -> bool:
        try:
            found = self._arm.get_or_none(self._path, AUTH_CONFIG_API)
        except (ArmError, httpx.HTTPError) as error:
            # 読めないときも、確かめられていないので、応えない。
            log.error("サインインの設定を読めない: %s", error)
            return False
        properties = (found or {}).get("properties", {})
        enabled = properties.get("platform", {}).get("enabled") is True
        action = properties.get("globalValidation", {}).get("unauthenticatedClientAction")
        return enabled and action == "RedirectToLoginPage"
