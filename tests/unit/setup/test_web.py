"""画面の受け口。見本（alzsetup.demo）を使い、押した順に、最後まで進める。"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from alzportal.app import REQUEST_MARK
from alzsetup import demo, web

MARK = {REQUEST_MARK: "1"}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(demo, "PACE", 0.0)
    with TestClient(demo.create("http://testserver"), follow_redirects=False) as client:
        yield client


@pytest.fixture
def signed_in(client: TestClient) -> TestClient:
    assert client.get("/signin/callback?state=demo&code=demo").headers["location"] == "/"
    return client


def _services(client: TestClient) -> web.Services:
    services: web.Services = client.app.state.setup.services  # type: ignore[attr-defined]
    return services


def _connect_repository(client: TestClient) -> None:
    form = client.post("/api/github/app", json={}).json()
    state = parse_qs(urlsplit(form["action"]).query)["state"][0]
    assert client.get(f"/github/callback?code=x&state={state}").headers["location"] == "/"
    client.get("/demo/github/installed")
    (repository,) = client.get("/api/repositories").json()
    assert client.post("/api/repository", json={"id": repository["id"]}).status_code == 200


def _answers(client: TestClient) -> dict[str, Any]:
    options = client.get("/api/options").json()
    answers: dict[str, Any] = options["answers"]
    roles = list(answers["subscriptions"])
    ids = [item["id"] for item in options["subscriptions"]]
    answers["subscriptions"] = dict(zip(roles, ids, strict=False))
    return answers


def _wait(client: TestClient, name: str) -> dict[str, Any]:
    for _ in range(200):
        state = client.get("/api/state").json()
        run = state[name] if name == "run" else state[name]["run"]
        if run["state"] in ("done", "failed"):
            return dict(run)
        time.sleep(0.02)
    raise AssertionError(run)


@pytest.mark.req("FR-SET-02")
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/options"),
        ("GET", "/api/repositories"),
        ("GET", "/api/installed"),
        ("POST", "/api/github/app"),
        ("POST", "/api/run"),
        ("POST", "/api/removal"),
        ("POST", "/api/retry"),
        ("POST", "/api/change"),
        ("POST", "/api/finish"),
    ],
)
def test_nothing_works_before_signing_in(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json={}).status_code == 401
    # 見知らぬ人には、だれが使っているかも見せない。
    assert client.get("/api/state").json() == {"person": None, "demo": True, "finished": False}


@pytest.mark.req("FR-SET-02")
def test_another_browser_is_a_stranger(signed_in: TestClient) -> None:
    assert signed_in.get("/api/state").json()["person"]["name"]
    signed_in.cookies.clear()
    assert signed_in.get("/api/state").json()["person"] is None
    signed_in.cookies.set(web.SESSION_COOKIE, "guess")
    assert signed_in.get("/api/repositories").status_code == 401


@pytest.mark.req("FR-SET-02")
def test_other_sites_cannot_push_the_buttons(signed_in: TestClient) -> None:
    """ほかのサイトのページからの送信は、この目印を付けられない。"""
    _services(signed_in).demo = False
    assert signed_in.post("/api/finish", json={}).status_code == 403
    assert signed_in.post("/api/finish", json={}, headers=MARK).status_code == 409
    headers = signed_in.get("/api/state").headers
    assert headers["cache-control"] == "no-store"
    assert "content-security-policy" in headers


@pytest.fixture
def stopped(signed_in: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """種まきで止まった、初期設定。"""

    monkeypatch.setattr(demo, "CASE", "refused")
    _connect_repository(signed_in)
    answers = _answers(signed_in) | {"billing_scope": demo.SECTION}
    assert signed_in.post("/api/run", json=answers).json() == {"faults": []}
    assert _wait(signed_in, "run")["state"] == "failed"
    return signed_in


@pytest.mark.req("FR-SET-04")
def test_settings_can_be_changed_after_a_failure(stopped: TestClient) -> None:
    """やり直しても通らない答え（使えない請求先など）は、選び直せる。前の答えから始まる。"""
    assert stopped.post("/api/change", json={}).json()["run"] is None
    answers = stopped.get("/api/options").json()["answers"]
    assert answers["billing_scope"] == demo.SECTION
    answers["billing_scope"] = ""
    assert stopped.post("/api/run", json=answers).json() == {"faults": []}
    # 動いている間と、終わった後は、選び直せない。
    assert stopped.post("/api/change", json={}).status_code == 409
    assert _wait(stopped, "run")["state"] == "done"
    assert stopped.post("/api/change", json={}).status_code == 409
    assert stopped.post("/api/run", json=answers).status_code == 409


@pytest.mark.req("FR-SET-02")
def test_expired_sign_in_starts_from_the_sign_in(stopped: TestClient) -> None:
    """サインインが切れたら、見知らぬ人と同じ扱いにせず、その場でサインインし直せる。"""
    _services(stopped).sign_in.person = None  # type: ignore[misc]
    state = stopped.get("/api/state").json()
    assert state["person"] is None and state["run"]["state"] == "failed"
    for method, path in (("GET", "/api/options"), ("POST", "/api/retry")):
        assert stopped.request(method, path, json={}).status_code == 401
    assert stopped.get("/signin/callback?state=demo&code=demo").headers["location"] == "/"
    assert stopped.post("/api/retry", json={}).status_code == 200


@pytest.mark.req("FR-SET-04")
def test_refused_repository_does_not_stay_chosen(
    signed_in: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """選べないリポジトリを選んだ後に、前に選んだリポジトリの設定で始めないこと。"""
    _connect_repository(signed_in)
    services = _services(signed_in)
    monkeypatch.setattr(services.hub, "download", lambda _: tmp_path)
    assert signed_in.post("/api/repository", json={"id": demo.REPOSITORY_ID}).status_code == 422
    assert signed_in.get("/api/state").json()["repository"] is None


def test_github_must_come_back_to_the_browser_that_started(signed_in: TestClient) -> None:
    signed_in.post("/api/github/app", json={})
    back = signed_in.get("/github/callback?code=x&state=forged").headers["location"]
    assert back == "/?problem=github-state"
    assert signed_in.post("/api/github/app", json={"organization": "a/b"}).status_code == 422


@pytest.mark.req("FR-SET-04")
def test_setup_goes_from_sign_in_to_a_portal(signed_in: TestClient) -> None:
    assert signed_in.get("/api/options").status_code == 409
    _connect_repository(signed_in)
    answers = _answers(signed_in)
    # 元の環境のサブスクリプションや連絡先を、最初の値にしない。
    assert answers["contacts"] == [demo.PERSON.account]

    found = signed_in.post("/api/check", json=answers).json()
    assert found["faults"] == []
    assert signed_in.post("/api/run", json=answers).json() == {"faults": []}
    assert signed_in.post("/api/run", json=answers).status_code == 409
    # 進めている間は、片付けを始められない。
    body = {"id": "x", "confirm": "alz"}
    assert signed_in.post("/api/removal", json=body).status_code == 409

    run = _wait(signed_in, "run")
    assert run["state"] == "done", run
    assert run["portal_url"].startswith("https://")
    assert signed_in.post("/api/finish", json={}).json()["finished"] is True


def test_choices_left_out_are_pointed_at(signed_in: TestClient) -> None:
    _connect_repository(signed_in)
    answers = _answers(signed_in) | {"contacts": []}
    faults = signed_in.post("/api/run", json=answers).json()["faults"]
    assert [fault["field"] for fault in faults] == ["contacts"]
    assert signed_in.get("/api/state").json()["run"] is None


@pytest.mark.req("FR-SET-05")
def test_everything_can_be_removed_without_github(
    signed_in: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert signed_in.get("/api/installed").json() == []
    monkeypatch.setattr(demo, "CASE", "installed")
    (found,) = signed_in.get("/api/installed").json()
    assert (found["root_id"], found["subscription"]) == ("alz", "contoso-portal")
    assert found["remaining"] == ["rg-alz-archive-jpe"]

    # 確かめの文字が違うものと、このテナントにないものは、始めない。
    wrong = {"id": found["id"], "confirm": "other"}
    assert signed_in.post("/api/removal", json=wrong).status_code == 422
    unknown = {"id": "/subscriptions/x/resourceGroups/y", "confirm": "alz"}
    assert signed_in.post("/api/removal", json=unknown).status_code == 404
    assert signed_in.get("/api/state").json()["removal"] is None

    right = {"id": found["id"], "confirm": "alz"}
    assert signed_in.post("/api/removal", json=right).json()["removal"]["root_id"] == "alz"
    assert signed_in.post("/api/removal", json=right).status_code == 409
    assert _wait(signed_in, "removal")["state"] == "done"
    assert signed_in.post("/api/finish", json={}).json()["finished"] is True


def test_unfinished_work_keeps_the_app(signed_in: TestClient) -> None:
    assert signed_in.post("/api/finish", json={}).status_code == 409
    assert signed_in.post("/api/retry", json={}).status_code == 409
