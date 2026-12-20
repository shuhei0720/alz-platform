"""紹介ページ（portal/public/intro/）と、管理者の学習ページ（portal/public/learn/）の GIF を作る。

見本のデータでポータルを起動し、利用者と同じように画面を操作して撮る。写るのは見本の人と会社だけ。

    (cd portal && npm ci && npm run build)                       画面をビルドする
    uv run --group e2e python tests/e2e/record.py intro          紹介ページの GIF をすべて撮る
    uv run --group e2e python tests/e2e/record.py learn deploy   学習ページの deploy だけを撮る

画面を変えたら撮り直す。見本の表示の帯（役と基盤の状態を選ぶもの）は、撮るときだけ隠す。
"""

from __future__ import annotations

import io
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
from PIL import Image
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

REPO = Path(__file__).resolve().parents[2]
PUBLIC = REPO / "portal" / "public"
DESKTOP = {"width": 1100, "height": 700}
PHONE = {"width": 390, "height": 760}
COLORS = 128
"""GIF の色の数。画面は色が少ないので、これで足りる（ファイルを小さくする）。"""
REQUEST_MARK = {"x-alzportal-request": "1"}
# 撮るときだけ、見本の表示の帯を隠す。押すものに、赤い枠を出す。
SETUP = """
addEventListener("DOMContentLoaded", () => {
  const style = document.createElement("style");
  style.textContent = `
    .demobar { display: none !important; }
    .intro-mark { position: absolute; z-index: 9999; pointer-events: none;
      border: 3px solid #d0362b; border-radius: 6px; box-shadow: 0 0 0 4px #d0362b33; }`;
  document.head.append(style);
});
"""
CONSULTED = "社内向けの問い合わせ窓口を作りたい。社員 300 人が使う。"
REASON = "月末のバッチ処理のために、サブネットを 1 つ足したい。"


class Film:
    """GIF の 1 本。画面を撮った絵と、それを出しておく時間を並べる。"""

    def __init__(self, page: Page, url: str, out: Path) -> None:
        self.page = page
        self.url = url
        self.out = out
        self.frames: list[tuple[Image.Image, int]] = []

    def snap(self, ms: int = 1200) -> None:
        self.page.wait_for_timeout(250)
        shot = Image.open(io.BytesIO(self.page.screenshot()))
        self.frames.append((shot.convert("RGB"), ms))

    def click(self, target: Locator, ms: int = 700) -> None:
        """押すものに枠を出して撮ってから、押す。"""
        target.scroll_into_view_if_needed()
        box = target.bounding_box()
        assert box is not None
        self.page.evaluate(
            """([x, y, w, h]) => {
              const mark = document.createElement("div");
              mark.className = "intro-mark";
              Object.assign(mark.style, {left: `${x + scrollX - 5}px`, top: `${y + scrollY - 5}px`,
                width: `${w + 10}px`, height: `${h + 10}px`});
              document.body.append(mark);
            }""",
            [box["x"], box["y"], box["width"], box["height"]],
        )
        self.snap(ms)
        self.page.evaluate("document.querySelectorAll('.intro-mark').forEach((m) => m.remove())")
        target.click()

    def type(self, target: Locator, text: str, step: int = 6) -> None:
        """少しずつ入れて、打っているように撮る。"""
        target.scroll_into_view_if_needed()
        for end in range(step, len(text) + step, step):
            target.fill(text[:end])
            self.snap(180)

    def scroll(self, pixels: int, ms: int = 1200) -> None:
        self.page.mouse.wheel(0, pixels)
        self.page.wait_for_timeout(400)
        self.snap(ms)

    def save(self, name: str) -> Path:
        palette = [frame.quantize(COLORS, dither=Image.Dither.NONE) for frame, _ in self.frames]
        path = self.out / f"{name}.gif"
        palette[0].save(
            path,
            save_all=True,
            append_images=palette[1:],
            duration=[ms for _, ms in self.frames],
            loop=0,
            optimize=True,
        )
        # 動きを減らす設定の人には、最後の絵（操作の結果）を出す。
        palette[-1].save(self.out / f"{name}.png", optimize=True)
        print(f"{path.relative_to(REPO)}: {len(self.frames)} 枚、{path.stat().st_size // 1024} KB")
        return path


@contextmanager
def portal() -> Iterator[str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    log = Path(tempfile.mkstemp(suffix=".log")[1])
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "alzportal", "--demo"],
            cwd=REPO,
            env={**os.environ, "PORT": str(port), "ALZPORTAL_DEMO_PACE": "0.3"},
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(100):
                try:
                    if httpx.get(f"{url}/healthz", timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.2)
            else:
                raise SystemExit(f"ポータルが起動しませんでした: {log.read_text()}")
            yield url
        finally:
            process.terminate()
            process.wait(timeout=10)


def open_page(browser: Browser, url: str, persona: str, viewport: dict[str, int]) -> Page:
    context = browser.new_context(
        viewport=viewport, base_url=url, is_mobile=viewport is PHONE, has_touch=viewport is PHONE
    )
    context.add_init_script(SETUP)
    page = context.new_page()
    as_person(page, url, persona)
    page.request.post("/api/demo/state", data={"state": "deployed"}, headers=REQUEST_MARK)
    return page


def as_person(page: Page, url: str, persona: str) -> None:
    page.context.add_cookies([{"name": "demo_user", "value": persona, "url": url}])


def consult(film: Film) -> None:
    """構成の相談: 作りたいものを書くと、エージェントが推奨の構成を出し、申請の下書きになる。"""
    page = film.page
    page.goto("/")
    film.snap(1000)
    film.click(page.get_by_role("link", name="相談", exact=True))
    film.snap(900)
    film.type(page.get_by_label("相談したいこと"), CONSULTED)
    film.snap(600)
    film.click(page.get_by_role("button", name="相談する"))
    proposal = page.get_by_role("region", name=re.compile("推奨の構成"))
    expect(proposal).to_be_visible(timeout=15_000)
    film.snap(1500)
    proposal.scroll_into_view_if_needed()
    film.snap(2200)
    film.scroll(420, 2200)
    film.click(proposal.get_by_role("link", name="この構成で払い出しを申請する"))
    expect(page.get_by_label("表示名")).to_have_value(re.compile(".+"))
    film.snap(2500)


def request(film: Film) -> None:
    """申請と承認: 利用者が申請を出し、基盤管理者が承認すると、パイプラインが Azure に適用する。"""
    page = film.page
    page.goto("/")
    film.snap(900)
    card = page.get_by_role("article", name="営業ポータル")
    film.click(card.get_by_role("link", name="申請する"))
    film.snap(800)
    film.click(page.get_by_role("link", name="VNet の払い出しと拡張"))
    film.snap(1200)
    subnets = page.get_by_role("group", name="サブネット").get_by_role("listitem")
    film.click(page.get_by_role("button", name="サブネットを足す"))
    film.type(subnets.nth(2).get_by_label("名前"), "snet-batch", step=5)
    film.type(subnets.nth(2).get_by_label("大きさ"), "27", step=2)
    film.type(page.get_by_label("申請の理由"), REASON, step=8)
    film.click(page.get_by_role("button", name="申請を出す"))
    expect(page.get_by_text("検査に通りました。基盤管理者が承認すると")).to_be_visible(
        timeout=20_000
    )
    film.snap(2200)

    as_person(page, film.url, "tanaka")
    page.goto("/")
    film.snap(1600)
    film.click(page.get_by_role("main").get_by_role("link", name="申請の一覧"))
    film.snap(900)
    waiting = page.get_by_role("table", name="対応を待っているもの")
    film.click(waiting.get_by_role("link", name="VNet の払い出しと拡張（営業ポータル）"))
    film.snap(1500)
    film.click(page.get_by_role("button", name="承認する"))
    dialog = page.get_by_role("dialog", name="この申請を承認しますか")
    film.click(dialog.get_by_role("button", name="承認する"))
    expect(page.get_by_text("Azure に適用しています")).to_be_visible()
    film.snap(1500)
    expect(page.get_by_text("適用が終わりました")).to_be_visible(timeout=20_000)
    film.snap(2500)


def diagram(film: Film) -> None:
    """構成図: Azure にあるものを読んで描く。状態（正常、差分あり、失敗など）が要素ごとに出る。"""
    page = film.page
    page.goto("/diagram")
    expect(page.get_by_role("region", name="階層の図")).to_be_visible()
    film.snap(1600)
    film.scroll(380, 1800)
    page.mouse.wheel(0, -380)
    views = page.get_by_role("navigation", name="切り口")
    film.click(views.get_by_role("link", name="ネットワーク"))
    film.snap(1200)
    film.scroll(380, 2000)
    page.mouse.wheel(0, -380)
    film.click(views.get_by_role("link", name="スタック"))
    film.snap(1200)
    film.scroll(380, 2200)


def dashboard(film: Film) -> None:
    """費用とセキュリティ: サブスクリプションごとに、費用、スコア、非準拠を見る。"""
    page = film.page
    page.goto("/")
    sales = page.get_by_role("article", name="営業ポータル")
    sales.scroll_into_view_if_needed()
    film.snap(1500)
    film.click(sales.get_by_role("link", name="費用と準拠を見る"))
    expect(page.get_by_role("heading", level=1)).to_have_text("営業ポータル")
    film.snap(1800)
    film.scroll(420, 2000)
    contents = page.get_by_role("navigation", name="表示する内容")
    contents.scroll_into_view_if_needed()
    film.click(contents.get_by_role("link", name="セキュリティ"))
    expect(page.get_by_role("heading", name="セキュアスコア")).to_be_visible()
    film.snap(1500)
    film.scroll(420, 2000)
    page.get_by_role("navigation", name="表示する内容").scroll_into_view_if_needed()
    film.click(page.get_by_role("navigation", name="表示する内容").get_by_role("link", name="準拠"))
    film.snap(1500)
    film.scroll(420, 2200)


def investigate(film: Film) -> None:
    """管理者の調査: お知らせから、エージェントにログとパイプラインを調べさせる。"""
    page = film.page
    page.goto("/")
    film.snap(1200)
    film.click(page.get_by_role("link", name="この件を調査する").first)
    expect(page.get_by_label("調べること")).to_have_value(re.compile(".+"))
    film.snap(1500)
    film.click(page.get_by_role("button", name="相談する"))
    expect(page.get_by_role("heading", name="次にやること")).to_be_visible(timeout=15_000)
    film.snap(1500)
    film.scroll(400, 2000)
    film.scroll(400, 2200)


def phone(film: Film) -> None:
    """スマホ: メニューを畳み、表はカードにする。横にずらさずに読める。"""
    page = film.page
    page.goto("/")
    film.snap(1300)
    film.scroll(500, 1300)
    film.click(page.get_by_role("button", name="メニューを開く"))
    film.snap(1000)
    film.click(page.get_by_role("link", name="構成図", exact=True))
    film.snap(1500)
    film.scroll(500, 1500)
    film.click(page.get_by_role("button", name="メニューを開く"))
    film.click(page.get_by_role("link", name="相談", exact=True))
    film.snap(1000)
    film.type(page.get_by_label("相談したいこと"), CONSULTED)
    film.click(page.get_by_role("button", name="相談する"))
    expect(page.get_by_role("region", name=re.compile("推奨の構成"))).to_be_visible(timeout=15_000)
    film.snap(1500)
    film.scroll(600, 1500)
    film.scroll(600, 2000)


# --- 管理者の学習ページ（portal/public/learn/）。どれも基盤管理者（田中）として撮る。


def approve(film: Film) -> None:
    """毎日: お知らせと、対応を待っている申請を見て、中身と検査の結果を確かめてから承認する。"""
    page = film.page
    # 撮る前に、利用者（佐藤）が予算の変更を申請しておく。
    as_person(page, film.url, "sato")
    page.goto("/requests/new/budget?landing_zone=sales-portal")
    page.get_by_label("月の予算").fill("50000")
    page.get_by_label("申請の理由").fill("利用者が増えたので、予算を上げたい。")
    page.get_by_role("button", name="申請を出す").click()
    expect(page.get_by_text("検査に通りました。")).to_be_visible(timeout=20_000)

    as_person(page, film.url, "tanaka")
    page.goto("/")
    film.snap(1800)
    film.scroll(300, 1500)
    page.mouse.wheel(0, -300)
    film.click(page.get_by_role("link", name="申請", exact=True))
    film.snap(1500)
    waiting = page.get_by_role("table", name="対応を待っているもの")
    film.click(waiting.get_by_role("link").first)
    film.snap(1800)
    film.scroll(400, 2200)
    film.scroll(400, 2000)
    film.click(page.get_by_role("button", name="承認する"))
    dialog = page.get_by_role("dialog", name="この申請を承認しますか")
    film.snap(1200)
    film.click(dialog.get_by_role("button", name="承認する"))
    expect(page.get_by_text("Azure に適用しています")).to_be_visible()
    film.snap(1500)
    expect(page.get_by_text("適用が終わりました")).to_be_visible(timeout=20_000)
    film.snap(2500)


def deploy(film: Film) -> None:
    """基盤のデプロイ: 管理の画面から起動し、段階ごとの進み具合を見る。"""
    page = film.page
    page.goto("/admin")
    film.snap(1500)
    film.scroll(350, 2000)
    page.mouse.wheel(0, -350)
    film.click(page.get_by_role("button", name="基盤をデプロイする"))
    dialog = page.get_by_role("dialog", name="基盤をデプロイしますか")
    film.snap(1800)
    film.click(dialog.get_by_role("button", name="デプロイを始める"))
    main = page.get_by_role("main")
    expect(main.get_by_text("デプロイ中")).to_be_visible()
    film.snap(1200)
    # 段階ごとに、待ち、実行中、成功と変わっていく。
    page.get_by_role("heading", name="いまのデプロイ").scroll_into_view_if_needed()
    for _ in range(6):
        film.snap(700)
    expect(main.get_by_text("デプロイ済み")).to_be_visible(timeout=30_000)
    film.snap(1500)
    page.get_by_role("heading", name="最後のデプロイ").scroll_into_view_if_needed()
    film.snap(2500)


def settings(film: Film) -> None:
    """基盤の構成: プロファイルと部品を選び、費用のかかるものを確かめて、申請として出す。"""
    page = film.page
    page.goto("/admin")
    section = page.get_by_role("link", name="基盤の構成を変える")
    section.scroll_into_view_if_needed()
    film.snap(1500)
    film.click(section)
    expect(page.get_by_role("heading", level=1)).to_have_text("基盤の構成")
    film.snap(1800)
    profile = page.get_by_label("プロファイル")
    film.click(profile)
    profile.select_option("production")
    film.snap(1500)
    film.scroll(450, 2000)
    film.scroll(450, 2000)
    film.type(page.get_by_label("申請の理由"), "本番に近い構成で、ログの集め方を確かめる。", step=8)
    film.click(page.get_by_role("button", name="申請を出す"))
    expect(page.get_by_role("table", name="変わるところ")).to_be_visible()
    film.snap(2000)
    film.scroll(400, 2200)


def recommendations(film: Film) -> None:
    """推奨事項: すべてのサブスクリプションの分をまとめて見て、受け入れるものを全体で除外する。"""
    page = film.page
    page.goto("/admin")
    film.click(page.get_by_role("link", name="推奨事項を見る"))
    expect(page.get_by_role("heading", level=1)).to_have_text("推奨事項（基盤全体）")
    film.snap(1800)
    found = page.get_by_role("region", name=re.compile("満たしていない推奨事項"))
    first = found.locator("details").first
    film.click(first.locator("summary"))
    film.snap(2000)
    film.scroll(350, 1800)
    film.click(first.get_by_role("link", name="基盤全体で除外する"))
    expect(page.get_by_role("heading", level=1)).to_have_text("基盤全体の適用除外")
    film.snap(1800)
    film.scroll(400, 1500)
    category = page.get_by_role("combobox", name="区分必須").last
    film.click(category)
    category.select_option("waiver")
    film.type(
        page.get_by_role("textbox", name="理由必須", exact=True),
        "共有キーで読むツールを、すべてのシステムで使っている。",
        step=8,
    )
    film.snap(2200)


def investigate_admin(film: Film) -> None:
    """調べる: 気になることを書くと、エージェントがログやパイプラインの記録を読んでまとめる。"""
    page = film.page
    page.goto("/admin")
    link = page.get_by_role("link", name="調査を始める")
    link.scroll_into_view_if_needed()
    film.snap(1300)
    film.click(link)
    expect(page.get_by_role("heading", level=1)).to_have_text("調査")
    film.snap(1200)
    film.type(
        page.get_by_label("調べること"),
        "昨日の夜から、営業ポータルのアラートが増えている。原因を調べて。",
    )
    film.click(page.get_by_role("button", name="相談する"))
    expect(page.get_by_role("heading", name="次にやること")).to_be_visible(timeout=15_000)
    film.snap(1500)
    film.scroll(400, 2000)
    film.scroll(400, 2200)


def ledger(film: Film) -> None:
    """台帳: サブスクリプション、DNS、ファイアウォール、適用除外、権限を、検索と絞り込みで見る。"""
    page = film.page
    page.goto("/ledger")
    film.snap(1500)
    film.type(page.get_by_role("searchbox", name="台帳の中を探す"), "営業", step=1)
    film.snap(1000)
    film.click(page.get_by_role("button", name="営業ポータル", exact=True))
    film.snap(2000)
    tabs = page.get_by_role("navigation", name="台帳の種類")
    for name in ("ファイアウォール", "適用除外", "権限"):
        film.click(tabs.get_by_role("link", name=name))
        film.snap(1500)
        film.scroll(350, 1800)
        page.mouse.wheel(0, -350)


def notices(film: Film) -> None:
    """定期通知: 実行の記録を見て、いますぐ実行する。Entra ID のログと、エージェントも見る。"""
    page = film.page
    page.goto("/admin")
    section = page.get_by_role("region", name="定期通知")
    section.scroll_into_view_if_needed()
    film.snap(1800)
    film.click(section.get_by_role("button", name="いますぐ実行する"))
    dialog = page.get_by_role("dialog", name="定期通知を、いますぐ実行しますか")
    film.snap(1500)
    film.click(dialog.get_by_role("button", name="実行する"))
    expect(dialog).to_have_count(0)
    expect(section.get_by_role("table").get_by_role("row").nth(1)).to_contain_text("完了")
    film.snap(1800)
    page.get_by_role("region", name="Entra ID のログ").scroll_into_view_if_needed()
    film.snap(2000)
    page.get_by_role("region", name="エージェントの利用状況").scroll_into_view_if_needed()
    film.snap(1800)
    film.scroll(450, 2200)


Scene = Callable[[Film], None]
PAGES: dict[str, list[tuple[str, str, dict[str, int], Scene]]] = {
    "intro": [
        ("consult", "yamada", DESKTOP, consult),
        ("request", "sato", DESKTOP, request),
        ("diagram", "sato", DESKTOP, diagram),
        ("dashboard", "sato", DESKTOP, dashboard),
        ("investigate", "tanaka", DESKTOP, investigate),
        ("phone", "sato", PHONE, phone),
    ],
    "learn": [
        ("approve", "tanaka", DESKTOP, approve),
        ("deploy", "tanaka", DESKTOP, deploy),
        ("settings", "tanaka", DESKTOP, settings),
        ("recommendations", "tanaka", DESKTOP, recommendations),
        ("investigate", "tanaka", DESKTOP, investigate_admin),
        ("ledger", "tanaka", DESKTOP, ledger),
        ("notices", "tanaka", DESKTOP, notices),
    ],
}
"""ページごとの場面。名前（GIF のファイル名）、撮る人、画面の大きさ、操作。"""


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in PAGES:
        raise SystemExit(f"使い方: record.py {{{','.join(PAGES)}}} [場面の名前 ...]")
    out = PUBLIC / sys.argv[1]
    out.mkdir(parents=True, exist_ok=True)
    only = set(sys.argv[2:])
    with portal() as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for name, persona, viewport, scene in PAGES[sys.argv[1]]:
            if only and name not in only:
                continue
            page = open_page(browser, url, persona, viewport)
            film = Film(page, url, out)
            scene(film)
            film.save(name)
            page.context.close()
        browser.close()


if __name__ == "__main__":
    main()
