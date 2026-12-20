"""基盤管理者の学習ページ（portal/public/learn/）が、そろっていること。

画面の GIF は tests/e2e/record.py が撮る（`record.py learn`）。画面を変えたら、撮り直す。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LEARN = REPO / "portal" / "public" / "learn"
HTML = (LEARN / "index.html").read_text(encoding="utf-8")
MAX_BYTES = 1_500_000
"""GIF 1 つの大きさの上限。ページを開く人の通信量を抑える。"""

pytestmark = pytest.mark.req("FR-PRT-36")


def test_page_uses_only_its_own_files_and_the_portal() -> None:
    used = re.findall(r'(?:src|srcset|href)="(/learn/[^"]+)"', HTML)

    assert used
    for path in used:
        assert (LEARN / path.removeprefix("/learn/")).is_file(), path
    # スクリプトも、外へのリンクも置かない（ポータルの CSP の内で、ただの HTML として読ませる）。
    assert "<script" not in HTML
    assert not re.findall(r'href="https?://', HTML)


def test_links_to_documents_point_to_documents_that_exist() -> None:
    """文書へのリンク（/docs/<ID>）は、リポジトリにある文書を指す。"""
    ids = set(re.findall(r'href="/docs/([A-Z]+-\d+)"', HTML))
    known = {
        path.name.split("-")[0] + "-" + path.name.split("-")[1] for path in REPO.glob("docs/*/*.md")
    }

    assert ids
    assert ids <= known, ids - known


def test_table_of_contents_leads_to_every_chapter() -> None:
    chapters = re.findall(r'<section class="chapter" aria-labelledby="([\w-]+)">', HTML)
    toc = re.findall(r'<li><a href="#([\w-]+)">', HTML)

    assert chapters == toc
    for chapter in chapters:
        assert f'id="{chapter}"' in HTML


def test_every_animation_has_a_still_picture_and_says_what_it_shows() -> None:
    gifs = sorted(LEARN.glob("*.gif"))
    images = re.findall(r"<img [^>]*>", HTML)

    assert len(gifs) == len(images) == 7
    for gif in gifs:
        assert gif.with_suffix(".png").is_file()
        assert gif.stat().st_size < MAX_BYTES, gif.name
        assert f'src="/learn/{gif.name}"' in HTML
    for image in images:
        alt = re.search(r'alt="([^"]*)"', image)
        assert alt and len(alt.group(1)) >= 20, image
        assert 'width="' in image and 'height="' in image


def test_no_personal_information_is_written() -> None:
    """撮るのは見本の人と会社だけ。ページの文にも、メールアドレスやテナントの名前を書かない。"""
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", HTML)
    assert "onmicrosoft.com" not in HTML
