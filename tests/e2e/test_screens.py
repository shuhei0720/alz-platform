"""見本のデータで起動したポータルを、画面から確かめる。"""

from __future__ import annotations

import re
from typing import Any

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.req("NFR-TST-07")

SALES = "aaaaaaaa-0000-4000-8000-000000000001"
NARROW = {"viewport": {"width": 390, "height": 844}}


def _cards(page: Page) -> Any:
    return page.get_by_role("main").get_by_role("article")


# --- ホーム -----------------------------------------------------------------


@pytest.mark.req("FR-PRT-18")
def test_user_sees_own_subscriptions_with_roles(page: Page) -> None:
    page.goto("/")

    expect(page.get_by_role("heading", level=1)).to_have_text("佐藤 花子 さん、こんにちは")
    expect(_cards(page)).to_have_count(2)
    sales = page.get_by_role("article", name="営業ポータル")
    expect(sales).to_contain_text("所有者")
    expect(sales).to_contain_text(SALES)
    expect(page.get_by_role("article", name="データ分析基盤")).to_contain_text("閲覧者")
    expect(sales.get_by_role("link", name="Azure ポータルで開く")).to_have_attribute(
        "href", re.compile(f"portal\\.azure\\.com/.*/subscriptions/{SALES}/overview")
    )


@pytest.mark.req("FR-PRT-18")
def test_switching_the_person_switches_what_is_shown(page: Page) -> None:
    page.goto("/")

    page.get_by_label("役", exact=True).select_option("suzuki")

    expect(page.get_by_role("heading", level=1)).to_have_text("鈴木 一郎 さん、こんにちは")
    expect(_cards(page)).to_have_count(1)
    # リソースグループにだけロールを持つ営業ポータルは、出ない。
    expect(page.get_by_role("article", name="採用サイト")).to_contain_text("共同作成者")


def test_person_without_subscriptions_is_told_why(page: Page, sign_in: Any) -> None:
    sign_in("yamada")
    page.goto("/")

    expect(page.get_by_text("表示できるサブスクリプションがありません")).to_be_visible()
    expect(_cards(page)).to_have_count(0)


@pytest.mark.req("FR-PRT-18")
def test_admin_sees_every_subscription(page: Page, sign_in: Any) -> None:
    sign_in("tanaka")
    page.goto("/")

    expect(page.get_by_role("heading", name="すべてのサブスクリプション")).to_be_visible()
    expect(_cards(page)).to_have_count(6)
    expect(page.get_by_role("article", name="管理用")).to_contain_text("基盤管理者として表示")
    expect(page.get_by_text("基盤管理者", exact=True)).to_be_visible()


@pytest.mark.req("FR-PRT-11")
def test_portal_works_without_the_platform(page: Page, platform_state: Any) -> None:
    page.goto("/")
    expect(page.get_by_text("基盤はデプロイされていません")).to_have_count(0)

    page.get_by_label("基盤", exact=True).select_option("none")

    expect(page.get_by_text("基盤はデプロイされていません")).to_be_visible()
    expect(page.get_by_text("いまは申請を受け付けていません")).to_be_visible()
    # サブスクリプションと文書は、基盤がなくても見られる。
    expect(_cards(page)).to_have_count(2)
    page.get_by_role("link", name="文書", exact=True).click()
    page.get_by_role("link", name="ポータルの使い方").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("ポータルの使い方")


# --- 管理 -------------------------------------------------------------------


@pytest.mark.req("FR-PRT-26", "NFR-SEC-01")
def test_administrator_sets_up_github_from_the_portal(
    page: Page, sign_in: Any, platform_state: Any
) -> None:
    sign_in("tanaka")
    platform_state("setup")
    page.goto("/")

    # 初期設定が残っていることを、ホームで知らせる。
    notice = page.get_by_text("初期設定が済んでいません")
    expect(notice).to_be_visible()
    page.get_by_role("link", name="管理の画面").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("管理")
    expect(page.get_by_role("row", name=re.compile("^contents"))).to_contain_text("読み書き")
    expect(page.get_by_role("link", name="GitHub でインストールする")).to_have_count(0)

    # 1. App を作る。GitHub の画面（見本では、すぐに戻ってくる）を通って、この画面に戻る。
    page.get_by_role("button", name="GitHub で App を作る").click()
    expect(page.get_by_text("GitHub App を作りました")).to_be_visible()
    expect(page.get_by_role("button", name="GitHub で App を作る")).to_have_count(0)

    # 2. リポジトリにインストールする。
    page.get_by_role("link", name="GitHub でインストールする").click()
    expect(page.get_by_text("初期設定は済んでいます")).to_be_visible()
    expect(page.get_by_text("済み", exact=True)).to_have_count(2)

    page.get_by_role("link", name="ホーム", exact=True).click()
    expect(page.get_by_role("heading", level=1)).to_contain_text("こんにちは")
    expect(notice).to_have_count(0)


@pytest.mark.req("FR-PRT-26")
def test_setup_that_did_not_start_here_is_refused(
    page: Page, sign_in: Any, platform_state: Any
) -> None:
    sign_in("tanaka")
    platform_state("setup")

    # ほかの場所から、作成の結果だけを持ち込む。
    page.goto("/setup/github/callback?code=demo-code&state=someone-else")

    expect(page.get_by_text("GitHub App を作れませんでした")).to_be_visible()
    expect(page.get_by_role("button", name="GitHub で App を作る")).to_be_visible()


@pytest.mark.req("FR-PRT-26")
def test_users_have_no_administration(page: Page) -> None:
    page.goto("/")
    expect(page.get_by_role("heading", level=1)).to_be_visible()
    expect(page.get_by_role("link", name="管理", exact=True)).to_have_count(0)

    page.goto("/admin")

    expect(page.get_by_text("基盤管理者だけが使えます")).to_be_visible()
    assert page.request.get("/api/setup").status == 403


# --- 文書 -------------------------------------------------------------------


@pytest.mark.req("FR-PRT-10")
def test_documents_are_grouped_and_readable(page: Page) -> None:
    page.goto("/")
    page.get_by_role("link", name="文書", exact=True).click()

    expect(page).to_have_url(re.compile("/docs$"))
    expect(page.get_by_role("link", name="文書", exact=True)).to_have_attribute(
        "aria-current", "page"
    )
    guides = page.get_by_role("region", name="利用者ガイド")
    expect(guides.get_by_role("link")).not_to_have_count(0)

    guides.get_by_role("link", name="ポータルの使い方").click()

    expect(page).to_have_url(re.compile("/docs/GUIDE-001$"))
    expect(page.get_by_role("heading", level=1)).to_have_text("ポータルの使い方")
    expect(page.get_by_role("article")).to_contain_text("GUIDE-001")


@pytest.mark.req("FR-PRT-10")
def test_links_between_documents_stay_in_the_portal(page: Page) -> None:
    page.goto("/docs/GUIDE-001")

    page.get_by_role("article").get_by_role("link", name="OPS-001").click()

    expect(page).to_have_url(re.compile("/docs/OPS-001$"))
    expect(page.get_by_role("heading", level=1)).to_contain_text("初期構築の手順")


@pytest.mark.req("FR-PRT-10")
def test_document_opens_from_its_address(page: Page) -> None:
    """文書の URL を人に渡せる。開き直しても、同じ文書が出る。"""
    page.goto("/docs/DES-007")
    expect(page.get_by_role("heading", level=1)).to_have_text("詳細設計書（ポータル）")

    page.reload()

    expect(page.get_by_role("heading", level=1)).to_have_text("詳細設計書（ポータル）")


@pytest.mark.req("FR-PRT-10")
def test_headings_list_jumps_to_the_section(page: Page) -> None:
    page.goto("/docs/DES-007")
    target = page.get_by_role("heading", name="11. パイプラインとテスト")
    expect(target).not_to_be_in_viewport()

    page.get_by_role("navigation", name="この文書の見出し").get_by_role(
        "link", name="11. パイプラインとテスト"
    ).click()

    expect(target).to_be_in_viewport()


@pytest.mark.req("FR-PRT-10")
def test_diagrams_are_drawn_and_can_be_enlarged(page: Page) -> None:
    page.goto("/docs/DES-007")
    figure = page.locator(".diagram").first
    expect(figure.locator("svg").first).to_be_visible()

    # 文字の幅を測りそこなうと、行が重なる。行の間隔が、文字の大きさより広いことを確かめる。
    gap, size = figure.locator("svg text:has(tspan + tspan)").first.evaluate(
        """text => {
            const [first, second] = text.querySelectorAll("tspan");
            return [second.getAttribute("y") - first.getAttribute("y"),
                    parseFloat(getComputedStyle(text).fontSize)];
        }"""
    )
    assert gap >= size

    figure.get_by_role("button", name="図を大きく表示").click()
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)


@pytest.mark.req("FR-PRT-10")
def test_search_finds_documents_by_their_text(page: Page) -> None:
    page.goto("/docs")
    box = page.get_by_role("searchbox", name="文書を探す")

    box.fill("インターネットへのフォールバック")
    hits = page.get_by_role("region", name="見つかった文書")
    expect(hits.get_by_role("link").first).to_contain_text("ADR-0006")
    hits.get_by_role("link").first.click()
    expect(page.get_by_role("heading", level=1)).to_contain_text("フォールバック")

    box.fill("どこにも書いていないことば")
    expect(page.get_by_text("見つかりませんでした")).to_be_visible()


# --- 行き先がないとき -------------------------------------------------------


@pytest.mark.req("FR-PRT-10")
def test_sidebar_and_article_foot_lead_to_other_documents(page: Page) -> None:
    page.goto("/")

    # サイドバーのカテゴリーから、その種類の一覧へ。
    page.get_by_role("navigation", name="カテゴリー").get_by_role(
        "link", name="設計", exact=True
    ).click()
    design = page.get_by_role("region", name="設計", exact=True)
    expect(design).to_be_in_viewport()
    design.get_by_role("link", name=re.compile("DES-002")).click()
    expect(page.get_by_role("article")).to_contain_text("DES-002")

    # 記事の末尾から、同じ種類の前後の文書へ。
    around = page.get_by_role("navigation", name="前後の文書")
    expect(around.get_by_role("link")).to_have_count(3)
    around.get_by_role("link").last.click()
    expect(page.get_by_role("article")).to_contain_text("DES-003")
    page.get_by_role("navigation", name="前後の文書").get_by_role("link", name="一覧").click()
    expect(page).to_have_url(re.compile(r"/docs#design$"))


def test_unknown_address_leads_back_home(page: Page) -> None:
    page.goto("/nowhere")
    expect(page.get_by_text("ページが見つかりません")).to_be_visible()

    page.get_by_role("link", name="ホームへ戻る").click()

    expect(page.get_by_role("heading", level=1)).to_contain_text("こんにちは")


def test_unknown_document_says_so(page: Page, browser_errors: list[str]) -> None:
    page.goto("/docs/DES-999")

    expect(page.get_by_role("alert")).to_contain_text("文書が見つかりません")
    # API が 404 を返したことを、ブラウザーがコンソールに書く。これは正しい動き。
    assert all("404" in error for error in browser_errors)
    browser_errors.clear()


# --- 使いやすさ -------------------------------------------------------------


@pytest.mark.req("FR-PRT-19")
@pytest.mark.browser_context_args(**NARROW)
def test_narrow_screen_folds_the_menu(page: Page) -> None:
    page.goto("/")
    menu = page.get_by_role("link", name="文書", exact=True)
    expect(menu).to_be_hidden()
    expect(_cards(page)).to_have_count(2)

    page.get_by_role("button", name="メニューを開く").click()
    expect(menu).to_be_visible()
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()

    page.get_by_role("button", name="メニューを開く").click()
    menu.click()

    expect(page).to_have_url(re.compile("/docs$"))
    expect(menu).to_be_hidden()


@pytest.mark.req("FR-PRT-19")
@pytest.mark.browser_context_args(**NARROW)
@pytest.mark.parametrize("path", ["/", "/docs", "/docs/DES-007", "/docs/REQ-001", "/admin"])
def test_narrow_screen_does_not_scroll_sideways(page: Page, sign_in: Any, path: str) -> None:
    sign_in("tanaka")
    page.goto(path)
    expect(page.get_by_role("heading", level=1)).to_be_visible()

    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")

    assert overflow <= 0


@pytest.mark.req("FR-PRT-19")
def test_keyboard_alone_reaches_the_documents(page: Page) -> None:
    page.goto("/")
    expect(page.get_by_role("heading", level=1)).to_be_visible()

    # 最初の Tab は、メニューを飛ばして本文へ移るリンク。
    page.keyboard.press("Tab")
    expect(page.get_by_role("link", name="本文へ移動")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_role("main")).to_be_focused()

    page.goto("/")
    expect(page.get_by_role("heading", level=1)).to_be_visible()
    for _ in range(8):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement.textContent.trim()") == "文書":
            break
    page.keyboard.press("Enter")

    expect(page).to_have_url(re.compile("/docs$"))


@pytest.mark.req("FR-PRT-19")
@pytest.mark.browser_context_args(color_scheme="dark")
def test_dark_setting_gives_dark_screens(page: Page) -> None:
    page.goto("/docs/DES-007")
    expect(page.locator(".diagram svg").first).to_be_visible()

    red, green, blue = page.evaluate(
        "getComputedStyle(document.body).backgroundColor.match(/\\d+/g).map(Number)"
    )

    assert max(red, green, blue) < 60


def test_every_screen_has_one_main_heading_and_a_title(page: Page, sign_in: Any) -> None:
    sign_in("tanaka")
    for path in ("/", "/docs", "/docs/GUIDE-001", "/admin"):
        page.goto(path)
        expect(page.get_by_role("heading", level=1)).to_have_count(1)
        expect(page).to_have_title(re.compile("ポータル"))
    assert page.locator("html").get_attribute("lang") == "ja"
