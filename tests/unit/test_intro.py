"""紹介ページ（portal/public/intro/）が、そろっていること。

画面の GIF は tests/e2e/record_intro.py が撮る。画面を変えたら、撮り直す。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
INTRO = REPO / "portal" / "public" / "intro"
HTML = (INTRO / "index.html").read_text(encoding="utf-8")
REPOSITORY = "https://github.com/shuhei0720/alz-platform"
MAX_BYTES = 1_500_000
"""GIF 1 つの大きさの上限。ページを開く人の通信量を抑える。"""

pytestmark = pytest.mark.req("FR-PRT-35")


def test_page_uses_only_its_own_files() -> None:
    used = re.findall(r'(?:src|srcset|href)="(/intro/[^"]+)"', HTML)

    assert used
    for path in used:
        assert (INTRO / path.removeprefix("/intro/")).is_file(), path
    # スクリプトは置かない（ポータルの CSP の内で、ただの HTML として読ませる）。
    # 外へのリンクは、リポジトリだけ。
    assert "<script" not in HTML
    assert set(re.findall(r'href="(https?://[^"]+)"', HTML)) == {REPOSITORY}


def test_every_animation_has_a_still_picture_and_says_what_it_shows() -> None:
    gifs = sorted(INTRO.glob("*.gif"))
    images = re.findall(r"<img [^>]*>", HTML)

    assert len(gifs) == len(images) == 6
    for gif in gifs:
        assert gif.with_suffix(".png").is_file()
        assert gif.stat().st_size < MAX_BYTES, gif.name
    for image in images:
        alt = re.search(r'alt="([^"]*)"', image)
        assert alt and len(alt.group(1)) >= 20, image
        assert 'width="' in image and 'height="' in image


def test_no_personal_information_is_written() -> None:
    """撮るのは見本の人と会社だけ。ページの文にも、メールアドレスやテナントの名前を書かない。"""
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", HTML)
    assert "onmicrosoft.com" not in HTML
