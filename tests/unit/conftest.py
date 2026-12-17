"""単体テストの共通部品。Azure には接続しない。"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from alzkit.paths import RepoPaths

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def repo() -> RepoPaths:
    """このリポジトリそのもの。読むだけのテストに使う。"""
    return RepoPaths(REPO_ROOT)


@pytest.fixture
def scratch_repo(tmp_path: Path) -> RepoPaths:
    """config/ と schemas/ を写した作業用のリポジトリ。書き換えるテストに使う。"""
    shutil.copytree(REPO_ROOT / "config", tmp_path / "config")
    shutil.copytree(REPO_ROOT / "schemas", tmp_path / "schemas")
    (tmp_path / "docs").mkdir()
    return RepoPaths(tmp_path)


@pytest.fixture
def edit_platform(scratch_repo: RepoPaths) -> Callable[[Callable[[dict[str, Any]], None]], None]:
    """作業用リポジトリの platform.yaml を書き換える。"""

    def edit(change: Callable[[dict[str, Any]], None]) -> None:
        path = scratch_repo.config / "platform.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    return edit
