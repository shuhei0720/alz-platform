"""検証で見つけた問題の表現。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Level = Literal["error", "warning"]


@dataclass(frozen=True)
class Problem:
    """検証で見つけた 1 件の問題。"""

    source: str
    """問題のあるファイル（リポジトリのルートからの相対パス）。"""

    location: str
    """ファイル内の位置。設定は `/regions/japaneast` の形、文書は行番号など。"""

    message: str
    level: Level = "error"

    def __str__(self) -> str:
        where = f"{self.source}:{self.location}" if self.location else self.source
        return f"[{self.level}] {where}: {self.message}"


def has_errors(problems: list[Problem]) -> bool:
    return any(p.level == "error" for p in problems)
