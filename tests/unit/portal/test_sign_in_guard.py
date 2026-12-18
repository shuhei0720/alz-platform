"""組み込み認証が有効でないときに、アプリが応えないこと（alzportal.auth.SignInGuard）。"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from alzkit import naming
from alzkit.arm import ArmClient
from alzkit.config import Platform
from alzportal import demo
from alzportal.app import Services, create_app
from alzportal.auth import CONFIRMED_FOR, RECHECK_AFTER, SignInGuard

pytestmark = pytest.mark.req("FR-PRT-01", "NFR-SEC-01")

ENFORCED = {
    "platform": {"enabled": True},
    "globalValidation": {"unauthenticatedClientAction": "RedirectToLoginPage"},
}


class Azure:
    """サインインの設定を返す Azure。`auth` を替えると、次の読み取りから変わる。"""

    def __init__(self, platform: Platform, auth: Any) -> None:
        self.auth = auth
        self.reads = 0
        self._path = f"{naming.portal(platform).app_id}/authConfigs/current"

    def arm(self) -> ArmClient:
        return ArmClient(demo.DemoCredential(), transport=httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == self._path
        self.reads += 1
        if self.auth is None:
            return httpx.Response(404, json={"error": {"code": "ResourceNotFound"}})
        if self.auth == "forbidden":
            return httpx.Response(403, json={"error": {"code": "AuthorizationFailed"}})
        return httpx.Response(200, json={"properties": self.auth})


def test_enforced_sign_in_is_confirmed(platform: Platform) -> None:
    assert SignInGuard(platform, Azure(platform, ENFORCED).arm()).enforced() is True


@pytest.mark.parametrize(
    "auth",
    [
        None,
        {},
        {**ENFORCED, "platform": {"enabled": False}},
        {**ENFORCED, "globalValidation": {"unauthenticatedClientAction": "AllowAnonymous"}},
        "forbidden",
    ],
    ids=["設定がない", "空", "無効", "サインインなしを通す", "設定を読めない"],
)
def test_anything_else_is_not_confirmed(platform: Platform, auth: Any) -> None:
    """組み込み認証が止めていないと、外から付けたヘッダーで別の人になりすませる。"""
    assert SignInGuard(platform, Azure(platform, auth).arm()).enforced() is False


def test_result_is_remembered_briefly_and_then_read_again(platform: Platform) -> None:
    """毎回は読まない。最初のデプロイの途中（設定がまだない）からは、すぐに立ち直る。"""
    azure = Azure(platform, None)
    now = [1000.0]
    guard = SignInGuard(platform, azure.arm(), clock=lambda: now[0])

    assert guard.enforced() is False
    assert guard.enforced() is False
    assert azure.reads == 1

    azure.auth = ENFORCED
    now[0] += RECHECK_AFTER
    assert guard.enforced() is True
    assert azure.reads == 2

    # だれかが無効にしたら、覚えている時間が過ぎた次のリクエストから応えない。
    azure.auth = {**ENFORCED, "platform": {"enabled": False}}
    now[0] += CONFIRMED_FOR - 1
    assert guard.enforced() is True
    now[0] += 1
    assert guard.enforced() is False
    assert azure.reads == 3


def test_app_answers_nothing_but_the_health_check_until_sign_in_is_enforced(
    services: Services,
) -> None:
    enforced = [False]
    client = TestClient(create_app(replace(services, sign_in_enforced=lambda: enforced[0])))

    assert client.get("/healthz").status_code == 200
    for path in ("/", "/api/session", "/api/docs", "/assets/app.js"):
        response = client.get(path)
        assert response.status_code == 503, path
        assert "サインインの設定" in response.json()["detail"]

    enforced[0] = True
    assert client.get("/api/session").status_code == 200
