"""デプロイしたポータルを、画面から確かめる。

読み取り専用の CI 用の ID（`plan`）としてサインインする。この ID は、テナント全体の閲覧者なので、
基盤用と払い出しのサブスクリプションが、閲覧者として見える。人ではないので、基盤管理者にはなれない。

確かめるのは、見本のデータでは確かめられないこと。サインイン、権限の判定、Azure の読み取りが、
実物で動くこと。画面の操作そのものは、test_screens.py が確かめる。
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from alzkit import config

REQUEST_MARK = {"x-alzportal-request": "1"}

pytestmark = [pytest.mark.deployed, pytest.mark.req("NFR-TST-07", "FR-CICD-12")]

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.req("FR-PRT-01", "FR-PRT-18")
def test_signed_in_identity_sees_the_subscriptions_it_can_read(page: Page) -> None:
    platform = config.load(REPO / "config")
    page.goto("/")

    expect(page.get_by_role("heading", level=1)).to_contain_text("こんにちは")
    cards = page.get_by_role("main").get_by_role("article")
    # 基盤用のサブスクリプションは、基盤をデプロイしていなくても、最上位の管理グループの下にある。
    expect(cards.filter(has_text=platform.subscriptions["management"])).to_have_count(1)
    expect(cards.filter(has_text=platform.subscriptions["management"])).to_contain_text("閲覧者")
    # CI 用の ID は、基盤管理者ではない。見本のデータの切り替えも出ない。
    expect(page.get_by_text("基盤管理者", exact=True)).to_have_count(0)
    expect(page.get_by_text("見本のデータで表示しています")).to_have_count(0)


@pytest.mark.req("FR-PRT-11")
def test_platform_state_is_read_from_azure(page: Page) -> None:
    page.goto("/")

    state = page.get_by_role("region", name="基盤の状態")
    expect(state).to_contain_text(config.load(REPO / "config").profile)
    expect(state).to_contain_text(re.compile("デプロイ済み|未デプロイ"))


@pytest.mark.req("FR-PRT-20", "FR-PRT-21", "FR-PRT-25")
def test_diagram_is_drawn_from_azure(page: Page) -> None:
    platform = config.load(REPO / "config")
    page.goto("/diagram")
    picture = page.get_by_role("region", name="階層の図")

    # 最上位の管理グループは、常設部分にある。基盤をデプロイしていなくても、実物を読める。
    groups = picture.get_by_role("button", name=re.compile("^管理グループ"))
    expect(groups.first).to_contain_text(platform.root_id)
    expect(groups.first).to_contain_text("正常")
    # その下は、設定にあるものを、あってもなくても描く（なければ「未デプロイ」）。
    expect(groups.nth(1)).to_contain_text(
        re.compile("正常|未デプロイ|デプロイ中|削除中|差分あり|失敗")
    )
    # 閲覧者として見えるサブスクリプションが、図に出る。
    expect(
        picture.get_by_role("button", name=re.compile("^サブスクリプション 管理用"))
    ).to_be_visible()

    found = page.request.get("/api/diagram").json()
    assert [view["key"] for view in found["views"]] == ["hierarchy", "network", "stacks"]
    # もとになった実行へのリンクは、基盤管理者にだけ返す。
    assert all(element["url"] == "" for element in found["elements"])


@pytest.mark.req("FR-PRT-10")
def test_documents_come_with_the_release(page: Page) -> None:
    page.goto("/docs")

    page.get_by_role("region", name="利用者ガイド").get_by_role(
        "link", name=re.compile("ポータルの使い方")
    ).click()
    expect(page.get_by_role("article")).to_contain_text("GUIDE-001")
    page.goto("/docs/DES-007")
    # 図を描く部品も、配布物から読める（ポータルのセキュリティの設定に反しない）。
    expect(page.locator(".diagram svg").first).to_be_visible()


@pytest.mark.req("NFR-SEC-01", "FR-PRT-26")
def test_portal_reaches_the_key_vault_with_its_own_identity(page: Page) -> None:
    """初期設定がどこまで済んでいるかを、キーコンテナーと GitHub から読める。

    読めないときは `unknown` になる。ポータルの ID へのロールが効くまで、数分かかることがある。
    ポータルは、状態を 1 分覚えているので、間を空けて確かめ直す。
    """
    deadline = time.monotonic() + 600
    while True:
        state = page.request.get("/api/session").json()["platform"]["github_app"]
        if state != "unknown" or time.monotonic() >= deadline:
            break
        time.sleep(30)

    assert state in ("none", "created", "installed", "lost")


@pytest.mark.req("FR-PRT-26")
def test_identity_that_is_not_an_administrator_cannot_set_up(page: Page) -> None:
    page.goto("/admin")

    expect(page.get_by_text("基盤管理者だけが使えます")).to_be_visible()
    assert page.request.get("/api/setup").status == 403
    assert page.request.post("/api/setup/github-app", headers=REQUEST_MARK).status == 403


@pytest.mark.req("FR-PRT-12")
def test_identity_that_is_not_an_administrator_cannot_deploy_or_destroy(page: Page) -> None:
    root_id = config.load(REPO / "config").root_id

    assert page.request.get("/api/platform/pipeline").status == 403
    assert page.request.post("/api/platform/deploy", data={}, headers=REQUEST_MARK).status == 403
    destroy = page.request.post(
        "/api/platform/destroy", data={"confirm": root_id}, headers=REQUEST_MARK
    )
    assert destroy.status == 403
    # 基盤の状態の中の「動いているもの」は、だれにでも返す（GitHub に聞けなければ、ない扱い）。
    assert "operation" in page.request.get("/api/session").json()["platform"]


def test_requests_without_a_token_are_sent_to_sign_in(page: Page, base_url: str) -> None:
    anonymous = page.context.browser.new_context()
    try:
        response = anonymous.request.get(f"{base_url}/api/session", max_redirects=0)
    finally:
        anonymous.close()

    assert response.status in (302, 401)
