"""リポジトリ内のパスの解決。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


def find_repo_root(start: Path | None = None) -> Path:
    """`config/` と `schemas/` を持つ最初の親ディレクトリを返す。"""
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / "config").is_dir() and (candidate / "schemas").is_dir():
            return candidate
    raise FileNotFoundError(
        f"{current} から上に、config/ と schemas/ を持つディレクトリが見つかりません"
    )


@dataclass(frozen=True)
class RepoPaths:
    root: Path

    @property
    def config(self) -> Path:
        return self.root / "config"

    @property
    def schemas(self) -> Path:
        return self.root / "schemas"

    @property
    def lib(self) -> Path:
        return self.root / "lib"

    @property
    def docs(self) -> Path:
        return self.root / "docs"

    @property
    def tests(self) -> Path:
        return self.root / "tests"

    def relative(self, path: Path) -> str:
        """問題の報告に使う、ルートからの相対パス。"""
        try:
            return path.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return path.as_posix()
