from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from alzkit.arm import ArmClient
from alzkit.config import Platform
from alzportal import demo
from alzportal.app import Services, create_app
from alzportal.auth import PRINCIPAL_HEADER, encode_principal
from alzportal.directory import Directory

from .conftest import sign_in

SALES = "aaaaaaaa-0000-4000-8000-000000000001"


@pytest.mark.req("FR-PRT-01")
def test_session_describes_the_person_and_the_platform(
    client: TestClient, platform: Platform
) -> None:
    session = sign_in(client, "tanaka").get("/api/session").json()

    assert session["user"] == {"name": "田中 恵", "email": "tanaka@example.com", "admin": True}
    assert session["platform"]["deployed"] is True
    assert session["platform"]["root_id"] == platform.root_id
    assert session["demo"]["persona"] == "tanaka"


@pytest.mark.req("FR-PRT-18")
def test_subscriptions_follow_the_person(client: TestClient) -> None:
    sato = sign_in(client, "sato").get("/api/subscriptions").json()
    yamada = sign_in(client, "yamada").get("/api/subscriptions").json()

    assert {item["display_name"]: item["level"] for item in sato} == {
        "営業ポータル": "owner",
        "データ分析基盤": "reader",
    }
    assert [item["can_request"] for item in sato if item["id"] == SALES] == [True]
    assert yamada == []


def _deployed(services: Services, *, through_sign_in: bool) -> TestClient:
    """デプロイ先と同じ組み立て。サインインした人の情報を、組み込み認証のヘッダーから読む。

    組み込み認証（同じレプリカの中のサイドカー）からの接続は、相手のアドレスが、自分のアドレスと同じ。
    """
    app = create_app(replace(services, principal_header=Services.principal_header))
    return TestClient(app, client=("testserver" if through_sign_in else "203.0.113.7", 50000))


@pytest.mark.req("FR-PRT-01")
def test_without_sign_in_nothing_is_answered(services: Services) -> None:
    client = _deployed(services, through_sign_in=True)

    for path in ("/api/session", "/api/subscriptions", "/api/docs", "/api/docs/DES-007"):
        assert client.get(path).status_code == 401

    header = encode_principal(demo.BY_KEY["sato"].principal)
    assert client.get("/api/session", headers={PRINCIPAL_HEADER: header}).status_code == 200


@pytest.mark.req("FR-PRT-01", "NFR-SEC-01")
def test_identity_header_is_ignored_unless_it_came_through_sign_in(services: Services) -> None:
    """組み込み認証を通らずに届いたリクエストは、ヘッダーを付けていても、だれでもない。

    組み込み認証がまだない・外されたときや、同じ環境のほかのアプリから直接届いたときに、
    ヘッダーを偽って別の人（基盤管理者を含む）になりすませないこと。
    """
    client = _deployed(services, through_sign_in=False)
    header = encode_principal(demo.BY_KEY["tanaka"].principal)

    for path in ("/api/session", "/api/subscriptions", "/api/docs"):
        assert client.get(path, headers={PRINCIPAL_HEADER: header}).status_code == 401


def test_health_needs_no_sign_in(services: Services) -> None:
    client = _deployed(services, through_sign_in=False)

    assert client.get("/healthz").json() == {"status": "ok"}


def test_requests_that_change_state_need_the_mark(services: Services) -> None:
    """ほかのサイトから送らせたリクエストを通さない。"""
    client = TestClient(create_app(services))

    response = client.post("/api/demo/state", json={"state": "none"})

    assert response.status_code == 403
    assert client.get("/api/session").json()["platform"]["deployed"] is True


@pytest.mark.req("FR-PRT-11")
def test_demo_state_switches_the_platform(client: TestClient) -> None:
    assert client.post("/api/demo/state", json={"state": "none"}).status_code == 200
    assert client.get("/api/session").json()["platform"]["deployed"] is False
    # 基盤がなくても、文書は見られる。
    assert client.get("/api/docs/DES-007").status_code == 200

    assert client.post("/api/demo/state", json={"state": "うそ"}).status_code == 400


def test_demo_controls_exist_only_in_demo(services: Services) -> None:
    client = TestClient(
        create_app(replace(services, demo=None)), headers={"x-alzportal-request": "1"}
    )

    assert client.post("/api/demo/state", json={"state": "none"}).status_code in {404, 405}
    assert client.get("/api/session").json()["demo"] is None


@pytest.mark.req("FR-PRT-10")
def test_documents_are_listed_read_and_searched(client: TestClient) -> None:
    index = client.get("/api/docs").json()
    document = client.get("/api/docs/DES-007").json()
    found = client.get("/api/docs/search", params={"q": "Key Vault"}).json()

    assert any(entry["id"] == "DES-007" for entry in index)
    assert document["markdown"].lstrip().startswith("# ")
    assert found and "snippet" in found[0]
    assert client.get("/api/docs/DES-999").status_code == 404


def test_unknown_api_path_is_not_a_screen(client: TestClient) -> None:
    response = client.get("/api/nowhere")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")


def test_answers_carry_security_headers(client: TestClient) -> None:
    api = client.get("/api/session")
    screen = client.get("/")

    for response in (api, screen):
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert response.headers["x-content-type-options"] == "nosniff"
    assert api.headers["cache-control"] == "no-store"


def test_screens_fall_back_to_the_same_page(client: TestClient) -> None:
    """画面の中の URL は、どれも同じ index.html を返す。画面の側が行き先を決める。"""
    for path in ("/", "/docs", "/docs/DES-007", "/nowhere"):
        response = client.get(path)
        assert response.status_code == 200
        assert "画面" in response.text
        assert response.headers["cache-control"] == "no-cache"

    assert "console.log" in client.get("/assets/app.js").text
    assert client.get("/favicon.svg").text == "<svg/>"


def test_files_outside_the_screens_are_not_served(client: TestClient, screens: Path) -> None:
    (screens.parent / "secret.txt").write_text("見せないもの", encoding="utf-8")

    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        assert "見せないもの" not in client.get(path).text


def test_api_only_when_there_are_no_screens(services: Services) -> None:
    client = TestClient(create_app(replace(services, static_dir=None)))

    assert client.get("/api/session").status_code == 200
    assert client.get("/").status_code == 404


def test_azure_failure_does_not_leak_details(services: Services, platform: Platform) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403, json={"error": {"code": "AuthorizationFailed", "message": "内部の ID を含む文"}}
        )

    arm = ArmClient(demo.DemoCredential(), transport=httpx.MockTransport(refuse))
    broken = replace(services, directory=Directory(platform, arm, dict))
    client = TestClient(create_app(broken), raise_server_exceptions=False)

    response = client.get("/api/subscriptions")

    assert response.status_code == 502
    assert "内部の ID" not in response.text
    assert "Azure から読み取れませんでした" in response.json()["detail"]
