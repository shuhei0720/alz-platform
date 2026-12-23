"""サインイン。使えるのは、ボタンを押した本人だけであること。"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from alzsetup.signin import ARM_SCOPES, ConsentNeeded, SignIn, SignInError

TENANT, CLIENT, OWNER = "tenant", "client", "owner"
ARM, GRAPH = "https://management.azure.com/.default", "https://graph.microsoft.com/.default"


class FakeEntra:
    """トークンの受け口。最後に送ったサインインの内容を覚えて、答えに入れる。"""

    def __init__(self) -> None:
        self.claims: dict[str, Any] = {
            "aud": CLIENT,
            "tid": TENANT,
            "oid": OWNER,
            "name": "見本 管理者",
            "preferred_username": "admin@contoso.example",
        }
        self.sent: list[dict[str, str]] = []
        self.refuse: Callable[[dict[str, str]], str] = lambda _: ""

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
        self.sent.append(body)
        if error := self.refuse(body):
            return httpx.Response(400, json={"error": error, "error_description": "AADSTS1\r\nx"})
        payload = base64.urlsafe_b64encode(json.dumps(self.claims).encode()).rstrip(b"=").decode()
        return httpx.Response(
            200,
            json={
                "id_token": f"h.{payload}.s",
                "refresh_token": f"refresh-{len(self.sent)}",
                "access_token": f"access-{len(self.sent)}",
                "expires_in": 3600,
            },
        )


@pytest.fixture
def entra() -> FakeEntra:
    return FakeEntra()


@pytest.fixture
def clock() -> list[float]:
    return [1_000_000.0]


@pytest.fixture
def sign_in(entra: FakeEntra, clock: list[float]) -> SignIn:
    return SignIn(
        tenant_id=TENANT,
        client_id=CLIENT,
        owner_id=OWNER,
        redirect_uri="https://setup.example.com/signin/callback",
        assertion=lambda: "assertion",
        transport=httpx.MockTransport(entra.handler),
        clock=lambda: clock[0],
    )


def _begin(sign_in: SignIn, entra: FakeEntra) -> dict[str, str]:
    """サインインの画面へ送るところまで。URL の中身を返す。"""
    query = {name: values[0] for name, values in parse_qs(urlsplit(sign_in.start()).query).items()}
    entra.claims["nonce"] = query["nonce"]
    return query


@pytest.mark.req("FR-SET-02")
def test_the_person_who_pushed_the_button_can_sign_in(sign_in: SignIn, entra: FakeEntra) -> None:
    query = _begin(sign_in, entra)
    person = sign_in.finish(query["state"], "code")

    assert (person.object_id, person.name) == (OWNER, "見本 管理者")
    # アプリは、秘密の文字列を持たない。符号は、このアプリが始めたサインインでだけ使える（PKCE）。
    first = entra.sent[0]
    assert "client_secret" not in first
    assert first["client_assertion"] == "assertion"
    digest = hashlib.sha256(first["code_verifier"].encode()).digest()
    assert query["code_challenge"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert query["code_challenge_method"] == "S256"


@pytest.mark.req("FR-SET-02")
@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"oid": "someone-else"}, "person"),
        ({"tid": "another-tenant"}, "token"),
        ({"aud": "another-app"}, "token"),
        ({"nonce": "replayed"}, "token"),
    ],
)
def test_nobody_else_can_use_the_app(
    sign_in: SignIn, entra: FakeEntra, changes: dict[str, str], reason: str
) -> None:
    query = _begin(sign_in, entra)
    entra.claims |= changes

    with pytest.raises(SignInError) as refused:
        sign_in.finish(query["state"], "code")

    assert refused.value.reason == reason
    assert sign_in.person is None
    with pytest.raises(SignInError):
        sign_in.get_token(ARM)


@pytest.mark.req("FR-SET-02")
def test_an_answer_is_accepted_once_and_only_for_a_while(
    sign_in: SignIn, entra: FakeEntra, clock: list[float]
) -> None:
    query = _begin(sign_in, entra)
    sign_in.finish(query["state"], "code")
    with pytest.raises(SignInError, match="state"):
        sign_in.finish(query["state"], "code")

    late = _begin(sign_in, entra)
    clock[0] += 16 * 60
    with pytest.raises(SignInError, match="state"):
        sign_in.finish(late["state"], "code")


def test_missing_consent_for_azure_sends_the_person_back(sign_in: SignIn, entra: FakeEntra) -> None:
    """Entra ID と Azure は、宛先が別。片方だけ同意した人を、もう一度送れること。"""
    query = _begin(sign_in, entra)
    entra.refuse = lambda body: (
        "interaction_required" if body["grant_type"] == "refresh_token" else ""
    )
    with pytest.raises(ConsentNeeded) as needed:
        sign_in.finish(query["state"], "code")
    assert needed.value.scopes == ARM_SCOPES


def test_tokens_are_reused_until_they_are_about_to_expire(
    sign_in: SignIn, entra: FakeEntra, clock: list[float]
) -> None:
    sign_in.finish(_begin(sign_in, entra)["state"], "code")
    first = sign_in.get_token(ARM)
    assert sign_in.get_token(ARM) is first
    assert sign_in.get_token(GRAPH) != first
    # 更新用のトークンは、受け取り直した新しいものを使う。
    assert entra.sent[-1]["refresh_token"] == f"refresh-{len(entra.sent) - 1}"

    clock[0] += 3400
    assert sign_in.get_token(ARM) != first
    second = sign_in.get_token(ARM)
    # 権限を変えた後は、取り直す。
    sign_in.forget_tokens()
    assert sign_in.get_token(ARM) != second


def test_refusal_never_carries_the_whole_answer(sign_in: SignIn, entra: FakeEntra) -> None:
    query = _begin(sign_in, entra)
    entra.refuse = lambda _: "invalid_client"
    with pytest.raises(SignInError) as refused:
        sign_in.finish(query["state"], "code")
    assert str(refused.value) == "refused: AADSTS1"
