"""ポータルの記録。ストレージのテーブル（`records`）に置く。

区切り（PartitionKey）で、種類を分ける。いまあるのは、操作の記録（`event`。だれが、いつ、何をしたか）。
申請者の氏名のように、リポジトリに出さないものは、ここにだけ置く（FR-PRT-08）。

認証は、ポータルのマネージド ID だけ。ストレージのアクセスキーは、無効にしてある。
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from alzkit.arm import AccessToken, TokenCredential
from alzportal.auth import Principal

TABLE_SCOPE = "https://storage.azure.com/.default"
TABLE_API = "2025-11-05"
EVENT = "event"

# 行の名前（RowKey）は、新しいものほど小さくする。テーブルは名前の順に返すので、新しい順に読める。
_END_OF_TIME = 10**13


class RecordsError(Exception):
    def __init__(self, response: httpx.Response) -> None:
        # 本文は載せない。記録の中身（氏名など）の写しが、エラーに入らないようにする。
        super().__init__(
            f"{response.request.method} {response.request.url.path} -> {response.status_code}"
        )


@dataclass(frozen=True)
class Event:
    at: str
    """いつ（UTC）。"""
    who: str
    """だれが（表示名）。"""
    what: str
    """何をしたか（`deploy`、`destroy` など）。"""
    target: str
    """何に対して。基盤のデプロイと削除では、パイプラインの実行の番号。"""


class Records:
    def __init__(
        self,
        account_url: str,
        table: str,
        credential: TokenCredential,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._credential = credential
        self._clock = clock
        self._table = table
        self._http = httpx.Client(base_url=account_url, transport=transport, timeout=10)
        self._token: AccessToken | None = None

    def add_event(self, who: Principal, what: str, target: str = "") -> None:
        """操作を 1 件、書き足す。書いたものは、変えない。"""
        now = self._clock()
        entity = {
            "PartitionKey": EVENT,
            # 同じ 1 ミリ秒の中の 2 件が、同じ名前にならないようにする。
            "RowKey": f"{_END_OF_TIME - int(now * 1000):013d}-{secrets.token_hex(4)}",
            "At": datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds"),
            "Who": who.name,
            "WhoId": who.object_id,
            "What": what,
            "Target": target,
        }
        headers = {"Prefer": "return-no-content"}
        self._checked(self._request("POST", f"/{self._table}", json=entity, headers=headers))

    def events(self, limit: int = 50) -> list[Event]:
        """新しい順に、`limit` 件まで。"""
        params = {"$filter": f"PartitionKey eq '{EVENT}'", "$top": str(limit)}
        response = self._checked(self._request("GET", f"/{self._table}()", params=params))
        found = response.json()["value"]
        return [Event(row["At"], row["Who"], row["What"], row["Target"]) for row in found]

    def _request(
        self, method: str, path: str, *, headers: dict[str, str] | None = None, **kwargs: Any
    ) -> httpx.Response:
        # 期限の 5 分前に取り直す。
        if self._token is None or self._token.expires_on - time.time() < 300:
            self._token = self._credential.get_token(TABLE_SCOPE)
        return self._http.request(
            method,
            path,
            headers={
                "Authorization": f"Bearer {self._token.token}",
                "x-ms-version": TABLE_API,
                # 付けないと、テーブルは XML で答える。
                "Accept": "application/json;odata=nometadata",
                **(headers or {}),
            },
            **kwargs,
        )

    @staticmethod
    def _checked(response: httpx.Response) -> httpx.Response:
        if response.is_error:
            raise RecordsError(response)
        return response
