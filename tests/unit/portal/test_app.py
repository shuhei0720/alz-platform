from __future__ import annotations

import time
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


@pytest.mark.req("FR-PRT-26")
def test_only_administrators_reach_the_setup(client: TestClient) -> None:
    sign_in(client, "sato")

    assert client.get("/api/setup").status_code == 403
    assert client.post("/api/setup/github-app", json={}).status_code == 403
    callback = client.get("/setup/github/callback?code=demo-code&state=x", follow_redirects=False)
    assert callback.status_code == 403


@pytest.mark.req("FR-PRT-26")
def test_administrator_creates_and_installs_the_github_app(
    client: TestClient, services: Services, hub: demo.DemoGitHub
) -> None:
    services.demo.set_state("setup")
    sign_in(client, "tanaka")
    assert client.get("/api/session").json()["platform"]["github_app"] == "none"
    assert client.get("/api/setup").json()["state"] == "none"

    registration = client.post("/api/setup/github-app", json={}).json()
    # 画面は、この宛先へ、App の設定を入れたフォームを送る。GitHub の代わりが、符号を付けて戻す。
    back = client.post(
        registration["action"],
        data={"manifest": "{}"},
        headers={"x-alzportal-request": ""},
        follow_redirects=False,
    )
    assert back.status_code == 303
    done = client.get(back.headers["location"], follow_redirects=False)

    assert done.headers["location"] == "/admin?setup=created"
    created = client.get("/api/setup").json()
    assert created["state"] == "created"
    # インストールは、GitHub の画面で行う。
    installed = client.get(created["install_url"], follow_redirects=False)
    assert installed.headers["location"].startswith("/admin")
    assert client.get("/api/setup").json()["state"] == "installed"
    assert client.get("/api/session").json()["platform"]["github_app"] == "installed"


@pytest.mark.req("FR-PRT-26")
def test_callback_that_did_not_start_here_changes_nothing(
    client: TestClient, services: Services, vault: demo.DemoVault
) -> None:
    """GitHub から戻ってきたリクエストは、この人がこの画面から始めたものだけを受け付ける。"""
    services.demo.set_state("setup")
    sign_in(client, "tanaka")
    url = "/setup/github/callback?code=demo-code&state="

    # 始めていない。
    nothing = client.get(url + "guess", follow_redirects=False)
    assert nothing.headers["location"] == "/admin?setup=state"
    # 始めたが、戻ってきた文字列が違う。
    client.post("/api/setup/github-app", json={})
    wrong = client.get(url + "guess", follow_redirects=False)
    assert wrong.headers["location"] == "/admin?setup=state"

    # ASCII でない文字列でも、落ちない。
    odd = client.get(url + "当てずっぽう", follow_redirects=False)
    assert odd.headers["location"] == "/admin?setup=state"

    assert vault.key is None
    assert client.get("/api/setup").json()["state"] == "none"


@pytest.mark.req("FR-PRT-26")
def test_second_app_is_not_created_while_one_is_alive(
    client: TestClient, services: Services, hub: demo.DemoGitHub
) -> None:
    sign_in(client, "tanaka")

    # 見本のはじめの状態は、インストールまで済んでいる。
    assert client.post("/api/setup/github-app", json={}).status_code == 409
    # GitHub の側で App が消されたら、作り直せる。
    hub.exists = hub.installed = False
    assert client.get("/api/setup").json()["state"] == "lost"
    assert client.post("/api/setup/github-app", json={}).status_code == 200


@pytest.mark.req("FR-PRT-26")
def test_forms_can_only_be_sent_to_the_portal_and_github(client: TestClient) -> None:
    policy = sign_in(client, "sato").get("/api/session").headers["content-security-policy"]

    assert "form-action 'self' https://github.com" in policy


# --- 基盤のデプロイと削除 ---------------------------------------------------


def _finish(hub: demo.DemoGitHub) -> None:
    """見本のパイプラインの時計を、動いている実行が終わるところまで進める。"""
    hub.clock = lambda: time.time() + 3600


@pytest.mark.req("FR-PRT-12")
def test_only_administrators_start_and_watch_the_pipeline(client: TestClient) -> None:
    sign_in(client, "sato")

    assert client.get("/api/platform/pipeline").status_code == 403
    assert client.post("/api/platform/deploy", json={}).status_code == 403
    assert client.post("/api/platform/destroy", json={"confirm": "alz"}).status_code == 403


@pytest.mark.req("FR-PRT-11", "FR-PRT-12", "FR-PRT-13")
def test_administrator_deploys_and_follows_the_progress(
    client: TestClient, hub: demo.DemoGitHub
) -> None:
    sign_in(client, "tanaka")
    client.post("/api/demo/state", json={"state": "none"})
    assert client.get("/api/session").json()["platform"]["operation"] is None

    started = client.post("/api/platform/deploy", json={})

    assert started.status_code == 200
    assert (started.json()["action"], started.json()["by"]) == ("deploy", "田中 恵")
    # 動いている間は、だれの画面にも、それが出る。
    sign_in(client, "sato")
    assert client.get("/api/session").json()["platform"]["operation"]["action"] == "deploy"
    sign_in(client, "tanaka")
    watching = client.get("/api/platform/pipeline").json()
    assert watching["shown"]["id"] == started.json()["id"]
    assert watching["shown"]["by"] == "田中 恵"
    assert watching["shown"]["steps"][0]["name"] == "bootstrap"
    assert watching["runs"][0]["id"] == started.json()["id"]

    _finish(hub)

    finished = client.get("/api/platform/pipeline").json()["shown"]
    assert finished["state"] == "succeeded"
    assert {step["state"] for step in finished["steps"]} == {"succeeded"}
    platform = client.get("/api/session").json()["platform"]
    assert (platform["deployed"], platform["operation"]) == (True, None)


@pytest.mark.req("FR-PRT-12")
def test_destroy_needs_the_root_id_typed(
    client: TestClient, hub: demo.DemoGitHub, platform: Platform
) -> None:
    sign_in(client, "tanaka")
    before = len(hub.runs)

    for wrong in ({}, {"confirm": ""}, {"confirm": platform.root_id.upper()}):
        refused = client.post("/api/platform/destroy", json=wrong)
        assert refused.status_code == 400
        assert "合っていません" in refused.json()["detail"]
    assert len(hub.runs) == before

    started = client.post("/api/platform/destroy", json={"confirm": platform.root_id})

    assert started.status_code == 200
    assert client.get("/api/session").json()["platform"]["operation"]["action"] == "destroy"
    _finish(hub)
    client.get("/api/platform/pipeline")
    assert client.get("/api/session").json()["platform"]["deployed"] is False


@pytest.mark.req("FR-PRT-12")
def test_second_start_is_refused_while_one_is_running(client: TestClient) -> None:
    sign_in(client, "tanaka")
    assert client.post("/api/platform/deploy", json={}).status_code == 200

    again = client.post("/api/platform/destroy", json={"confirm": "alz"})

    assert again.status_code == 409
    assert "いま動いています" in again.json()["detail"]


@pytest.mark.req("FR-PRT-12", "FR-PRT-26")
def test_pipeline_waits_for_the_setup(client: TestClient, hub: demo.DemoGitHub) -> None:
    sign_in(client, "tanaka")
    client.post("/api/demo/state", json={"state": "setup"})

    assert client.get("/api/platform/pipeline").json() == {"runs": [], "shown": None}
    refused = client.post("/api/platform/deploy", json={})
    assert refused.status_code == 409
    assert "初期設定" in refused.json()["detail"]
    assert client.get("/api/session").json()["platform"]["operation"] is None


@pytest.mark.req("FR-PRT-11")
def test_github_failure_leaves_the_rest_of_the_portal_working(
    client: TestClient, services: Services
) -> None:
    sign_in(client, "tanaka")
    assert client.get("/api/session").json()["platform"]["github_app"] == "installed"

    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "内部のこと"})

    services.github._http._transport = httpx.MockTransport(refuse)
    services.github._token = None

    # GitHub に聞けなくても、ホームは出る。動いているものは「ない」として扱う。
    assert client.get("/api/session").json()["platform"]["operation"] is None
    failed = TestClient(client.app, raise_server_exceptions=False, cookies=client.cookies).get(
        "/api/platform/pipeline"
    )
    assert failed.status_code == 502
    assert "内部のこと" not in failed.text
    assert "GitHub を操作できませんでした" in failed.json()["detail"]
