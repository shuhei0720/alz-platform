"""初期設定アプリの画面。見本のデータで、押した順に最後まで進める。"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest
from playwright.sync_api import Page, expect

from alzsetup import demo
from tests.e2e.conftest import REPO

SCREENS = REPO / "src" / "alzsetup" / "static" / "setup.html"


@contextmanager
def _started(**env: str) -> Iterator[str]:
    if not SCREENS.is_file():
        pytest.fail("画面がビルドされていません。portal/ で npm ci と npm run build を実行する")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [sys.executable, "-m", "alzsetup", "--demo"],
        env={**os.environ, "PORT": str(port), "ALZSETUP_DEMO_PACE": "0.1", **env},
        cwd=REPO,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{url}/api/state").is_success:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            pytest.fail("見本が起動しない")
        yield url
    finally:
        process.terminate()
        process.wait(10)


@pytest.fixture
def setup_url(base_url: str) -> Iterator[str]:
    """何もないテナント。"""
    with _started() as url:
        yield url


@pytest.fixture
def installed_url(base_url: str) -> Iterator[str]:
    """すでにポータルがあるテナント。"""
    with _started(ALZSETUP_DEMO_CASE="installed") as url:
        yield url


def _sign_in(page: Page, url: str) -> None:
    page.goto(url)
    page.get_by_role("link", name="Azure にサインインする").click()


def _connect_repository(page: Page) -> None:
    page.get_by_role("button", name="GitHub App を作る").click()
    page.get_by_role("link", name="Create GitHub App").click()
    page.get_by_role("link", name="GitHub で入れる").click()
    page.get_by_role("link", name="Install").click()
    page.get_by_role("button", name=re.compile("を使う$")).click()


def _choose_subscriptions(page: Page) -> None:
    ids = {name: key for key, name in demo.SUBSCRIPTIONS.items()}
    subscriptions = page.get_by_role("group", name="サブスクリプション")
    for role, name in {
        "ポータルとパイプライン": "contoso-portal",
        "管理": "contoso-management",
        "接続": "contoso-connectivity",
        "セキュリティ": "contoso-security",
    }.items():
        subscriptions.get_by_label(role, exact=True).select_option(value=ids[name])


def _run(page: Page) -> None:
    page.get_by_role("button", name="確かめて、次へ").click()
    page.get_by_role("button", name="実行する").click()


@pytest.mark.req("FR-SET-02", "FR-SET-04")
def test_setup_from_the_first_sign_in_to_the_portal(page: Page, setup_url: str) -> None:
    _sign_in(page, setup_url)
    _connect_repository(page)

    # 選び忘れは、送る前に、その場所で知らせる。
    page.get_by_role("button", name="確かめて、次へ").click()
    expect(page.get_by_text("直すところがあります")).to_be_visible()

    _choose_subscriptions(page)
    _run(page)

    expect(page.get_by_text("ポータルができました")).to_be_visible(timeout=60_000)
    expect(page.get_by_role("link", name="ポータルを開く")).to_have_attribute(
        "href", re.compile("^https://")
    )
    page.get_by_role("button", name="初期設定アプリを消す").click()
    page.get_by_role("dialog").get_by_role("button", name="初期設定アプリを消す").click()
    expect(page.get_by_text("初期設定は終わりました")).to_be_visible()


@pytest.mark.req("FR-SET-04")
def test_person_merges_the_settings_when_main_is_protected(page: Page, base_url: str) -> None:
    """保護された main には、アプリからは書けない。PR を作る画面へ案内し、マージを待つ。"""
    with _started(ALZSETUP_DEMO_CASE="protected") as url:
        _sign_in(page, url)
        _connect_repository(page)
        _choose_subscriptions(page)
        _run(page)
        ask = page.get_by_text("プル リクエストを作ってください", exact=True)
        expect(ask).to_be_visible(timeout=60_000)
        with page.expect_popup() as opened:
            page.get_by_role("link", name="プル リクエストを作る").click()
        opened.value.get_by_role("link", name="Merge pull request").click()
        expect(page.get_by_text("ポータルができました")).to_be_visible(timeout=60_000)
        expect(ask).to_be_hidden()


@pytest.mark.req("FR-SET-04")
def test_settings_are_chosen_again_after_a_failure(page: Page, base_url: str) -> None:
    """やり直しても通らない答えは、前の答えを残したまま、選び直せる。"""
    with _started(ALZSETUP_DEMO_CASE="refused") as url:
        _sign_in(page, url)
        _connect_repository(page)
        _choose_subscriptions(page)
        billing = page.get_by_label("新しいサブスクリプションの請求先")
        billing.select_option(value=demo.SECTION)
        _run(page)
        expect(page.get_by_text("請求先の所有者が要ります")).to_be_visible(timeout=60_000)
        page.get_by_role("button", name="設定を選び直す").click()
        expect(billing).to_have_value(demo.SECTION)
        billing.select_option(value="")
        _run(page)
        expect(page.get_by_text("ポータルができました")).to_be_visible(timeout=60_000)


@pytest.mark.req("FR-SET-05")
def test_everything_is_removed_from_the_same_app(page: Page, installed_url: str) -> None:
    _sign_in(page, installed_url)
    page.get_by_role("button", name="全部消す").click()

    dialog = page.get_by_role("dialog")
    # 残ってしまうものを、始める前に知らせる。
    expect(dialog.get_by_text("rg-alz-archive-jpe")).to_be_visible()
    start = dialog.get_by_role("button", name="全部消し始める")
    expect(start).to_be_disabled()
    dialog.get_by_label(re.compile("確かめるために")).fill("alz")
    start.click()

    expect(page.get_by_text("全部消えました")).to_be_visible(timeout=60_000)
    page.get_by_role("button", name="初期設定アプリを消す").click()
    page.get_by_role("dialog").get_by_role("button", name="初期設定アプリを消す").click()
    expect(page.get_by_text("片付けは終わりました")).to_be_visible()


@pytest.mark.req("FR-SET-02", "FR-PRT-19")
def test_setup_speaks_english_on_a_phone(page: Page, setup_url: str) -> None:
    page.set_viewport_size({"width": 390, "height": 800})
    page.goto(setup_url)
    page.get_by_label("表示する言語").select_option("en")
    expect(page.get_by_role("heading", name="Azure Landing Zones setup")).to_be_visible()
    page.get_by_role("link", name="Sign in to Azure").click()
    expect(page.get_by_role("button", name="Create the GitHub App")).to_be_visible()
    # 横にはみ出さない。
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= 390
