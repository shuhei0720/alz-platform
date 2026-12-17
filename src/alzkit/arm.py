"""実環境テスト用の、Azure Resource Manager の読み取りクライアント。

Terraform を通さずに Azure の実際の状態を見るために使う。読み取り（GET と
Resource Graph の検索）だけを行い、変更はしない。
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any, Protocol

import httpx

ARM_ENDPOINT = "https://management.azure.com"
ARM_SCOPE = "https://management.azure.com/.default"
RESOURCE_GRAPH_API_VERSION = "2024-04-01"
RETRY_STATUS = {429, 500, 502, 503, 504}


class AccessToken(Protocol):
    token: str
    expires_on: int


class TokenCredential(Protocol):
    def get_token(self, *scopes: str) -> AccessToken: ...


class ArmError(Exception):
    def __init__(self, response: httpx.Response) -> None:
        self.status_code = response.status_code
        try:
            self.code = response.json()["error"]["code"]
        except (ValueError, KeyError, TypeError):
            self.code = ""
        super().__init__(
            f"{response.request.method} {response.request.url} -> "
            f"{response.status_code} {self.code}".rstrip()
        )


class ArmClient:
    def __init__(
        self,
        credential: TokenCredential,
        *,
        transport: httpx.BaseTransport | None = None,
        max_attempts: int = 5,
        sleep: Any = time.sleep,
    ) -> None:
        self._credential = credential
        self._http = httpx.Client(base_url=ARM_ENDPOINT, transport=transport, timeout=60)
        self._max_attempts = max_attempts
        self._sleep = sleep
        self._token: AccessToken | None = None

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> ArmClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- 公開メソッド -------------------------------------------------------

    def get(self, path: str, api_version: str, **params: str) -> dict[str, Any]:
        """リソース ID などのパスを GET する。"""
        return self._request("GET", path, params={"api-version": api_version, **params}).json()

    def get_or_none(self, path: str, api_version: str) -> dict[str, Any] | None:
        """`get` と同じ。リソースがなければ None。"""
        try:
            return self.get(path, api_version)
        except ArmError as error:
            if error.status_code == 404:
                return None
            raise

    def list(self, path: str, api_version: str, **params: str) -> Iterator[dict[str, Any]]:
        """一覧を、次ページをたどりながら 1 件ずつ返す。"""
        response = self._request("GET", path, params={"api-version": api_version, **params})
        while True:
            page = response.json()
            yield from page.get("value", [])
            next_link = page.get("nextLink")
            if not next_link:
                return
            response = self._request("GET", next_link)

    def graph(
        self,
        query: str,
        *,
        subscriptions: list[str] | None = None,
        management_groups: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Resource Graph を検索し、全ページの行を返す。"""
        body: dict[str, Any] = {"query": query, "options": {"resultFormat": "objectArray"}}
        if subscriptions:
            body["subscriptions"] = subscriptions
        if management_groups:
            body["managementGroups"] = management_groups

        rows: list[dict[str, Any]] = []
        while True:
            page = self._request(
                "POST",
                "/providers/Microsoft.ResourceGraph/resources",
                params={"api-version": RESOURCE_GRAPH_API_VERSION},
                json=body,
            ).json()
            rows += page.get("data", [])
            skip_token = page.get("$skipToken")
            if not skip_token:
                return rows
            body["options"] = {**body["options"], "$skipToken": skip_token}

    # --- 内部 ---------------------------------------------------------------

    def _bearer(self) -> str:
        # 期限の 5 分前に取り直す。
        if self._token is None or self._token.expires_on - time.time() < 300:
            self._token = self._credential.get_token(ARM_SCOPE)
        return self._token.token

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(1, self._max_attempts + 1):
            response = self._http.request(
                method, url, headers={"Authorization": f"Bearer {self._bearer()}"}, **kwargs
            )
            if response.status_code not in RETRY_STATUS or attempt == self._max_attempts:
                break
            self._sleep(_retry_delay(response, attempt))
        if response.is_error:
            raise ArmError(response)
        return response


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    retry_after = response.headers.get("Retry-After", "")
    if retry_after.isdigit():
        return min(float(retry_after), 60.0)
    return min(2.0**attempt, 60.0)
