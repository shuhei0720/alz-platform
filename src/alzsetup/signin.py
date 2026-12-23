"""サインイン。認可コードと PKCE で、サインインした人の代わりに Azure と Entra ID を操作する。

アプリは、シークレットを持たない。アプリであることは、マネージド ID のトークンで示す
（アプリの登録が、このマネージド ID を信頼している。setup/main.bicep）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

AUTHORITY = "https://login.microsoftonline.com"
ARM_SCOPES = "https://management.azure.com/user_impersonation"
# 種まきが使う Microsoft Graph の権限。サインインした人が持つロールの範囲でだけ、効く。
GRAPH_PERMISSIONS = (
    # サインインした人の ID と、テナントのドメインを読む
    "User.Read",
    # ポータルのサインイン用のアプリ登録を作る。初期設定アプリの登録を消す
    "Application.ReadWrite.All",
    # パイプラインとポータルの ID に、Graph の権限を与える。基盤管理者のロールを割り当てる
    "AppRoleAssignment.ReadWrite.All",
    # ポータルへのサインインに要る権限に、テナント全体で同意する
    "DelegatedPermissionGrant.ReadWrite.All",
    # テナントの既定の利用者の権限を絞る
    "Policy.ReadWrite.Authorization",
    # 全部消すときに、エージェントの ID と、そのブループリントを消す
    "AgentIdentity.DeleteRestore.All",
    "AgentIdentityBlueprint.DeleteRestore.All",
)
GRAPH_SCOPES = " ".join(
    f"https://graph.microsoft.com/{permission}" for permission in GRAPH_PERMISSIONS
)
BASE_SCOPES = "openid profile offline_access"
# サインインの画面から戻ってくるまで、待つ時間。
PENDING_SECONDS = 15 * 60


class SignInError(Exception):
    """サインインできない。`reason` は、画面に出す文言を選ぶための短い名前。"""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


class ConsentNeeded(SignInError):
    """サインインはできたが、もう 1 つの宛先への同意が要る。`scopes` で、もう一度送る。"""

    def __init__(self, scopes: str) -> None:
        super().__init__("consent")
        self.scopes = scopes


@dataclass(frozen=True)
class Token:
    token: str
    expires_on: int


@dataclass(frozen=True)
class Person:
    """サインインした人。"""

    object_id: str
    name: str
    account: str


@dataclass(frozen=True)
class _Pending:
    verifier: str
    nonce: str
    expires: float


class SignIn:
    """1 人分のサインイン。`get_token` で、Azure と Graph のトークンを返す。"""

    def __init__(
        self,
        *,
        tenant_id: str,
        client_id: str,
        owner_id: str,
        redirect_uri: str,
        assertion: Callable[[], str],
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """`owner_id` は、使ってよい人（ボタンを押した人のオブジェクト ID）。

        `assertion` は、アプリであることを示すトークンを返す。
        """
        self._tenant_id = tenant_id
        self._client_id = client_id
        self._owner_id = owner_id
        self._redirect_uri = redirect_uri
        self._assertion = assertion
        self._clock = clock
        self._http = httpx.Client(
            base_url=f"{AUTHORITY}/{tenant_id}/oauth2/v2.0", transport=transport, timeout=30
        )
        self._pending: dict[str, _Pending] = {}
        self._tokens: dict[str, Token] = {}
        self._refresh_token = ""
        self._lock = threading.RLock()
        self.person: Person | None = None

    def start(self, scopes: str = GRAPH_SCOPES) -> str:
        """サインインの画面の URL。"""
        now = self._clock()
        self._pending = {
            state: pending for state, pending in self._pending.items() if pending.expires > now
        }
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        self._pending[state] = _Pending(verifier, nonce, now + PENDING_SECONDS)
        digest = hashlib.sha256(verifier.encode()).digest()
        query = {
            "client_id": self._client_id,
            "response_type": "code",
            "redirect_uri": self._redirect_uri,
            "response_mode": "query",
            "scope": f"{BASE_SCOPES} {scopes}",
            "state": state,
            "nonce": nonce,
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
        }
        return f"{AUTHORITY}/{self._tenant_id}/oauth2/v2.0/authorize?{urlencode(query)}"

    def finish(self, state: str, code: str) -> Person:
        """戻ってきた符号を、トークンに引き換える。ボタンを押した人でなければ、断る。"""
        pending = self._pending.pop(state, None)
        if pending is None or pending.expires <= self._clock():
            raise SignInError("state")
        answer = self._redeem(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self._redirect_uri,
                "code_verifier": pending.verifier,
            }
        )
        # Entra ID から直接（TLS で）受け取ったものなので、署名は確かめ直さない
        # （OpenID Connect Core 1.0 の 3.1.3.7）。
        claims = _claims(answer.get("id_token", ""))
        if (
            claims.get("aud") != self._client_id
            or claims.get("tid") != self._tenant_id
            or claims.get("nonce") != pending.nonce
        ):
            raise SignInError("token")
        if claims.get("oid") != self._owner_id:
            raise SignInError("person")
        with self._lock:
            self._refresh_token = answer.get("refresh_token", "")
            self._tokens.clear()
            self.person = Person(
                claims["oid"], claims.get("name", ""), claims.get("preferred_username", "")
            )
        # Azure も、同じサインインで使えるか。使えなければ、同意の画面へもう一度送る。
        self.get_token("https://management.azure.com/.default")
        return self.person

    def forget_tokens(self) -> None:
        """覚えているトークンを捨てる。権限を変えた後に、新しいものを取り直すため。"""
        with self._lock:
            self._tokens.clear()

    def get_token(self, *scopes: str, **_: Any) -> Token:
        """宛先（`https://…/.default`）のトークン。期限の 5 分前までは、同じものを返す。"""
        resource = scopes[0].removesuffix("/.default").rstrip("/")
        wanted = {
            "https://management.azure.com": ARM_SCOPES,
            "https://graph.microsoft.com": GRAPH_SCOPES,
        }[resource]
        with self._lock:
            found = self._tokens.get(resource)
            if found and found.expires_on - self._clock() > 300:
                return found
            if not self._refresh_token:
                raise SignInError("signed-out")
            try:
                answer = self._redeem(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": self._refresh_token,
                        "scope": f"{BASE_SCOPES} {wanted}",
                    }
                )
            except _Interaction as error:
                # 期限切れか、同意が要る。画面は、サインインの段に戻る。
                self.person = None
                raise ConsentNeeded(wanted) from error
            self._refresh_token = answer.get("refresh_token") or self._refresh_token
            token = Token(answer["access_token"], int(self._clock()) + int(answer["expires_in"]))
            self._tokens[resource] = token
            return token

    def _redeem(self, data: dict[str, str]) -> dict[str, Any]:
        try:
            response = self._http.post(
                "/token",
                data={
                    "client_id": self._client_id,
                    "client_assertion_type": (
                        "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
                    ),
                    "client_assertion": self._assertion(),
                    **data,
                },
            )
            answer = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise SignInError("unreachable") from error
        if response.is_success:
            return dict(answer)
        # 説明には、ID が入るが、トークンは入らない。
        detail = str(answer.get("error_description", "")).splitlines()[:1]
        if answer.get("error") in ("interaction_required", "consent_required", "invalid_grant"):
            raise _Interaction("interaction", *detail)
        raise SignInError("refused", *detail)


class _Interaction(SignInError):
    """もう一度、サインインの画面を通らないと、トークンを受け取れない。"""


def _claims(token: str) -> dict[str, Any]:
    try:
        payload = token.split(".")[1]
        return dict(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))))
    except (IndexError, ValueError, TypeError) as error:
        raise SignInError("token") from error
