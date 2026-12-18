"""見本のデータで起動したポータルを、画面から確かめる。"""

from __future__ import annotations

import re
from typing import Any

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.req("NFR-TST-07")

SALES = "aaaaaaaa-0000-4000-8000-000000000001"
REQUEST_MARK = {"x-alzportal-request": "1"}
NARROW = {"viewport": {"width": 390, "height": 844}}
# 指で操作するスマホ。幅が狭いだけの窓（NARROW）と違い、押すものを大きくする決まりも効く。
PHONE = {**NARROW, "has_touch": True, "is_mobile": True}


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
    assert page.request.get("/api/platform/pipeline").status == 403
    started = page.request.post("/api/platform/deploy", data={}, headers=REQUEST_MARK)
    assert started.status == 403


@pytest.mark.req("FR-PRT-12", "FR-PRT-13")
def test_administrator_destroys_and_deploys_the_platform(
    page: Page, sign_in: Any, platform_state: Any
) -> None:
    sign_in("tanaka")
    page.goto("/admin")
    main = page.get_by_role("main")
    expect(main.get_by_text("デプロイ済み")).to_be_visible()
    expect(page.get_by_role("heading", name="最後のデプロイ")).to_contain_text("成功")
    history = page.get_by_role("table").filter(has=page.get_by_role("columnheader", name="だれが"))
    expect(history.get_by_role("row").nth(1)).to_contain_text("定期実行")

    # 削除は、最上位の管理グループ ID を入力するまで、始められない。
    page.get_by_role("button", name="基盤を削除する").click()
    dialog = page.get_by_role("dialog", name="基盤を削除しますか")
    start = dialog.get_by_role("button", name="削除を始める")
    expect(start).to_be_disabled()
    dialog.get_by_role("textbox").fill("al")
    expect(start).to_be_disabled()
    dialog.get_by_role("textbox").fill("alz")
    start.click()

    # 動いている間は、進み具合が出て、次のものを始められない。
    expect(main.get_by_text("削除中")).to_be_visible()
    expect(page.get_by_role("heading", name="いまの削除")).to_be_visible()
    expect(page.get_by_role("button", name="基盤をデプロイする")).to_be_disabled()
    expect(page.get_by_role("button", name="基盤を削除する")).to_be_disabled()
    expect(page.get_by_role("complementary").get_by_text("削除中")).to_be_visible()
    steps = page.get_by_role("list").filter(has_text="残っているものがないことの確認")
    expect(steps.get_by_role("listitem").first).to_contain_text("払い出し")

    # 終わると、基盤がない状態になる。だれが起動したかが、履歴に残る。
    expect(main.get_by_text("未デプロイ")).to_be_visible(timeout=30_000)
    expect(page.get_by_role("heading", name="最後の削除")).to_contain_text("成功")
    expect(page.get_by_role("progressbar")).to_have_attribute("aria-valuenow", "8")
    newest = history.get_by_role("row").nth(1)
    expect(newest).to_contain_text("削除")
    expect(newest).to_contain_text("田中 恵")
    page.get_by_role("link", name="ホーム", exact=True).click()
    expect(page.get_by_text("基盤はデプロイされていません")).to_be_visible()

    # もう一度、デプロイする。
    page.get_by_role("link", name="管理の画面").click()
    page.get_by_role("button", name="基盤をデプロイする").click()
    page.get_by_role("dialog", name="基盤をデプロイしますか").get_by_role(
        "button", name="デプロイを始める"
    ).click()
    expect(main.get_by_text("デプロイ中")).to_be_visible()
    page.get_by_role("link", name="ホーム", exact=True).click()
    expect(page.get_by_text("基盤をデプロイしています")).to_be_visible()

    page.get_by_role("link", name="管理", exact=True).click()
    expect(main.get_by_text("デプロイ済み")).to_be_visible(timeout=30_000)
    expect(page.get_by_role("heading", name="最後のデプロイ")).to_contain_text("成功")
    expect(page.get_by_role("progressbar")).to_have_attribute("aria-valuenow", "8")


@pytest.mark.req("FR-PRT-12")
def test_closing_the_question_starts_nothing(page: Page, sign_in: Any) -> None:
    sign_in("tanaka")
    page.goto("/admin")

    page.get_by_role("button", name="基盤を削除する").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("textbox").fill("alz")
    dialog.get_by_role("button", name="やめる").click()

    expect(dialog).to_have_count(0)
    expect(page.get_by_role("main").get_by_text("デプロイ済み")).to_be_visible()
    expect(page.get_by_role("button", name="基盤を削除する")).to_be_enabled()


@pytest.mark.req("FR-PRT-12", "FR-PRT-26")
def test_platform_waits_for_the_setup(page: Page, sign_in: Any, platform_state: Any) -> None:
    sign_in("tanaka")
    platform_state("setup")
    page.goto("/admin")

    # 初期設定が先に出て、基盤のデプロイは、まだ押せない。
    expect(page.get_by_role("heading", level=2).first).to_have_text("初期設定")
    expect(page.get_by_text("初期設定（GitHub との連携）が済むと")).to_be_visible()
    expect(page.get_by_role("button", name="基盤をデプロイする")).to_have_count(0)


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
@pytest.mark.browser_context_args(**PHONE)
def test_phone_keeps_the_menu_at_hand_while_reading(page: Page) -> None:
    page.goto("/docs/DES-007")
    # 図を描き終えるまでは、文書の長さが変わる。描き終えてから、位置を比べる。
    expect(page.locator(".diagram svg").first).to_be_visible()
    expect(page.locator(".diagram.skeleton")).to_have_count(0)
    page.evaluate("window.scrollTo(0, 3000)")
    before = page.evaluate("window.scrollY")
    assert before > 0

    # 長い文書の途中でも、題字の帯は上に残っていて、メニューを開ける。
    # tap() は、押す前に要素を画面の中へ動かそうとして、上に残る帯では位置をずらす。
    # 指と同じに、場所を押す。
    button = page.get_by_role("button", name="メニューを開く").bounding_box()
    assert button
    page.touchscreen.tap(button["x"] + button["width"] / 2, button["y"] + button["height"] / 2)
    home = page.get_by_role("navigation", name="メニュー").get_by_role("link", name="ホーム")
    expect(home).to_be_in_viewport()
    # メニューは本文に重ねて出す。読んでいた位置は動かない。
    assert page.evaluate("window.scrollY") == before

    home.tap()

    expect(page.get_by_role("heading", level=1)).to_contain_text("こんにちは")


@pytest.mark.req("FR-PRT-19")
@pytest.mark.browser_context_args(**PHONE)
def test_phone_reaches_a_section_from_the_top_of_the_document(page: Page) -> None:
    page.goto("/docs/DES-007")
    target = page.get_by_role("heading", name="11. パイプラインとテスト")
    expect(target).not_to_be_in_viewport()

    page.locator("summary").filter(has_text="この文書の見出し").tap()
    page.get_by_role("navigation", name="この文書の見出し").get_by_role(
        "link", name="11. パイプラインとテスト"
    ).tap()

    expect(target).to_be_in_viewport()
    # 上に残る帯の下に、見出しが隠れない。
    masthead = page.locator(".masthead").bounding_box()
    heading = target.bounding_box()
    assert masthead and heading
    assert heading["y"] >= masthead["y"] + masthead["height"]


@pytest.mark.req("FR-PRT-19")
@pytest.mark.browser_context_args(**PHONE)
def test_phone_shows_tables_as_cards(page: Page) -> None:
    page.goto("/docs/DES-007")
    table = page.get_by_role("article").locator("table").first
    expect(table).to_be_visible()

    # 列の見出しは出さず、行ごとの札にして、欄の前に見出しを付ける。横には動かさない。
    expect(table.locator("thead")).to_be_hidden()
    headers = table.locator("thead th").all_text_contents()
    labels = (
        table.locator("tbody tr")
        .first.locator("td")
        .evaluate_all("cells => cells.map(cell => getComputedStyle(cell, '::before').content)")
    )
    assert labels[1:] == [f'"{header}"' for header in headers[1:]]
    widths = table.locator("tbody td").evaluate_all(
        "cells => cells.map(cell => cell.getBoundingClientRect().right)"
    )
    assert max(widths) <= NARROW["viewport"]["width"]


@pytest.mark.req("FR-PRT-19")
@pytest.mark.browser_context_args(**PHONE)
def test_phone_enlarges_diagrams_to_a_readable_size(page: Page) -> None:
    page.goto("/docs/DES-007")
    figure = page.locator(".diagram").first
    expect(figure.locator("svg").first).to_be_visible()

    figure.get_by_role("button", name="図を大きく表示").tap()

    # 画面いっぱいに開き、図は縮めずに出す。はみ出す分は、指で動かして見る。
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    box = dialog.bounding_box()
    assert box and box["width"] == NARROW["viewport"]["width"]
    area = dialog.locator(".diagram__large")
    scale = area.locator("svg").evaluate(
        "svg => svg.getBoundingClientRect().width / svg.viewBox.baseVal.width"
    )
    assert scale >= 0.99
    assert area.evaluate("area => area.scrollWidth > area.clientWidth")

    dialog.get_by_role("button", name="閉じる").tap()
    expect(page.get_by_role("dialog")).to_have_count(0)


@pytest.mark.req("FR-PRT-19")
@pytest.mark.browser_context_args(**PHONE)
@pytest.mark.parametrize("path", ["/", "/docs", "/docs/DES-007", "/admin"])
def test_phone_gives_fingers_room(page: Page, sign_in: Any, path: str) -> None:
    sign_in("tanaka")
    page.goto(path)
    expect(page.get_by_role("heading", level=1)).to_be_visible()
    page.get_by_role("button", name="メニューを開く").tap()

    _assert_room_for_fingers(page)


@pytest.mark.req("FR-PRT-19", "FR-PRT-12")
@pytest.mark.browser_context_args(**PHONE)
def test_phone_starts_and_follows_a_destroy(page: Page, sign_in: Any, platform_state: Any) -> None:
    sign_in("tanaka")
    page.goto("/admin")

    # 確かめの窓は、画面に収まり、指で押せる。
    page.get_by_role("button", name="基盤を削除する").tap()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    box = dialog.bounding_box()
    assert box and box["x"] >= 0 and box["x"] + box["width"] <= 390
    _assert_room_for_fingers(page)
    dialog.get_by_role("textbox").fill("alz")
    dialog.get_by_role("button", name="削除を始める").tap()

    # 進み具合は、横にはみ出さずに読める。
    expect(page.get_by_role("heading", name="いまの削除")).to_be_visible()
    expect(page.get_by_role("progressbar")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0
    _assert_room_for_fingers(page)
    expect(page.get_by_role("main").get_by_text("未デプロイ")).to_be_visible(timeout=30_000)


def _assert_room_for_fingers(page: Page) -> None:
    """押すもの（ボタン、入力欄、メニューや一覧のリンク）が、指で押せる大きさか。

    文の中のリンクは、行の高さのままでよい。見本のデータを切り替える帯は、見本のときだけの
    道具なので数えない。
    """
    small, fine = page.evaluate(
        """() => {
            const shown = element => element.getClientRects().length > 0;
            const all = selector => [...document.querySelectorAll(selector)]
                .filter(element => shown(element) && !element.closest(".demobar"));
            const height = element =>
                (element.closest("label.field") ?? element).getBoundingClientRect().height;
            const pressed = all("button, summary, input, select, nav a, li > a:only-child");
            return [
                pressed.filter(element => height(element) < 40)
                    .map(element => element.textContent.trim().slice(0, 20) || element.tagName),
                all("input, select, textarea")
                    .filter(element => parseFloat(getComputedStyle(element).fontSize) < 16)
                    .map(element => element.tagName),
            ];
        }"""
    )

    assert small == []
    # 文字が 16px より小さい入力欄は、iOS が入力のときに画面を拡大してしまう。
    assert fine == []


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
