"""このリポジトリの文書（docs/）を、ポータルで見せる。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from alzkit import docs
from alzkit.paths import RepoPaths

KIND_BY_PREFIX = {
    "GUIDE": "guide",
    "REQ": "requirements",
    "DES": "design",
    "ADR": "decision",
    "OPS": "operations",
}
SNIPPET_RADIUS = 60
MAX_RESULTS = 30


@dataclass(frozen=True)
class Entry:
    id: str
    title: str
    kind: str
    status: str
    updated: str
    path: str
    """リポジトリの中の場所（docs/ からの相対パス）。文書の中のリンクを解決するのに使う。"""
    body: str

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "kind": self.kind,
            "status": self.status,
            "updated": self.updated,
            "path": self.path,
        }


class Library:
    def __init__(self, paths: RepoPaths) -> None:
        documents, _ = docs.read_documents(paths)
        self._entries = {
            document.id: Entry(
                id=document.id,
                title=str(document.meta.get("title", document.id)),
                kind=KIND_BY_PREFIX.get(document.id.split("-", 1)[0], "other"),
                status=str(document.meta.get("status", "")),
                updated=str(document.meta.get("updated", "")),
                path=document.path.relative_to(paths.docs).as_posix(),
                body=document.body,
            )
            for document in documents
            if document.id
        }

    def index(self) -> list[dict[str, Any]]:
        return [entry.summary() for entry in sorted(self._entries.values(), key=lambda e: e.id)]

    def get(self, document_id: str) -> Entry | None:
        return self._entries.get(document_id)

    def search(self, text: str) -> list[dict[str, Any]]:
        """題名と本文から探す。大文字と小文字は区別しない。

        空白で区切った語ごとに探す（エージェントは、語を並べて探す）。多くの語を含むものを先に、
        同じ数なら、題名に含む語の多いものを先に返す。語を 1 つも含まないものは返さない。
        """
        terms = list(dict.fromkeys(text.lower().split()))
        if not terms:
            return []
        found: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
        for entry in self._entries.values():
            title, body = entry.title.lower(), entry.body.lower()
            hits = [term for term in terms if term in title or term in body]
            if not hits:
                continue
            in_title = sum(term in title for term in hits)
            position = min((body.find(term) for term in hits if term in body), default=-1)
            found.append(
                (
                    (-len(hits), -in_title, entry.id),
                    {**entry.summary(), "snippet": _snippet(entry.body, position)},
                )
            )
        return [item for _, item in sorted(found, key=lambda pair: pair[0])][:MAX_RESULTS]


# 抜粋から取り除く、Markdown の記号（見出し、表、強調、コード、リンク先）。
MARKUP = re.compile(r"\]\([^)]*\)?|[#|*`\[\]]|^[-:| ]+$", re.MULTILINE)


def _snippet(body: str, position: int) -> str:
    """見つかった場所の前後を、1 行にして返す。本文になければ、最初の段落。"""
    if position < 0:
        position = 0
    start = max(0, position - SNIPPET_RADIUS)
    end = min(len(body), position + SNIPPET_RADIUS)
    text = " ".join(MARKUP.sub(" ", body[start:end]).split())
    return ("…" if start > 0 else "") + text + ("…" if end < len(body) else "")
