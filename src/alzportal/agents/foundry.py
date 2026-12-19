"""Foundry のエージェントを呼ぶ（docs/adr/ADR-0036-agents-on-foundry-projects.md）。

- 版: 定義の中身から計算した札（ハッシュ）が同じ版を探し、なければ作る。呼ぶときは、版を指定する。
- 応答: エージェントが、ポータルの関数（ツール）を呼んだら、ポータルで実行して結果を返し、
  答えが出るまで続ける。使ったトークン数は、そのすべての応答の合計。
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from alzkit.arm import AccessToken, TokenCredential

log = logging.getLogger("alzportal")

FOUNDRY_SCOPE = "https://ai.azure.com/.default"
AGENTS_API = "v1"
TIMEOUT = 180.0
"""1 回の回答にかけてよい秒数。ツールの呼び出しを含めて。"""
ANSWERING_ROUNDS = 2
"""答えを出す関数（呼び出しの上限に数えないもの）を呼べる回の数。出し直しの 1 回を含む。"""
RETRY_STATUS = {500, 502, 503, 504}
ATTEMPTS = 3

Run = Callable[[str, dict[str, Any]], str]
"""ポータルの関数を実行する。名前と引数を受け取り、結果（JSON の文字列）を返す。"""


@dataclass(frozen=True)
class Usage:
    """使ったトークン数。`input_tokens` は、キャッシュから読んだ分と、書いた分を含む。"""

    input_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.input_tokens + other.input_tokens,
            self.cached_tokens + other.cached_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
            self.output_tokens + other.output_tokens,
        )

    @classmethod
    def of(cls, response: Mapping[str, Any]) -> Usage:
        usage = response.get("usage") or {}
        details = usage.get("input_tokens_details") or {}
        return cls(
            int(usage.get("input_tokens") or 0),
            int(details.get("cached_tokens") or 0),
            int(details.get("cache_write_tokens") or 0),
            int(usage.get("output_tokens") or 0),
        )


@dataclass(frozen=True)
class ToolCall:
    name: str
    server: str
    """MCP サーバーの名前（`azure`、`learn`）。ポータルの関数なら `portal`。"""
    failed: bool = False


@dataclass(frozen=True)
class Answer:
    text: str
    response_id: str
    usage: Usage
    tools: tuple[ToolCall, ...]


class FoundryError(Exception):
    """答えが出なかった。それまでに使ったトークン数（`usage`）も、利用の量に数える。"""

    def __init__(self, message: str, *, status: int = 0, usage: Usage | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.usage = usage or Usage()


class Crowded(FoundryError):
    """モデルの処理量の上限に掛かった。少し待てば、聞ける。"""


class Blocked(FoundryError):
    """コンテンツフィルターが止めた（プロンプトへの攻撃、間接の攻撃など）。"""


class NoProject(FoundryError):
    """プロジェクトがない（払い出しのスタックが、まだ作っていない）。"""


@dataclass
class _Loop:
    """1 回の回答の途中の状態。"""

    deadline: float
    usage: Usage = Usage()
    tools: list[ToolCall] = field(default_factory=list)
    calls: int = 0


class Foundry:
    def __init__(
        self,
        endpoint: str,
        credential: TokenCredential,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._credential = credential
        self._http = httpx.Client(base_url=endpoint, transport=transport, timeout=TIMEOUT)
        self._clock = clock
        self._sleep = sleep
        self._token: AccessToken | None = None
        self._versions: dict[tuple[str, str, str], str] = {}
        self._lock = threading.Lock()

    # --- 版 -----------------------------------------------------------------

    def version(self, project: str, name: str, definition: dict[str, Any], digest: str) -> str:
        """札が `digest` の版。なければ作る。分かった版は、覚えておく。"""
        key = (project, name, digest)
        with self._lock:
            if key in self._versions:
                return self._versions[key]
            path = f"/api/projects/{project}/agents/{name}/versions"
            found = next(
                (
                    item["version"]
                    for item in self._listed(path)
                    if (item.get("metadata") or {}).get("hash") == digest
                ),
                None,
            )
            if found is None:
                body = {"definition": definition, "metadata": {"hash": digest}}
                found = str(self._call("POST", path, body, self._clock() + 60)["version"])
                log.info("エージェントの版を作った: %s/%s %s", project, name, found)
            self._versions[key] = found
            return found

    def _listed(self, path: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        params: dict[str, str] = {"limit": "100"}
        while True:
            page = self._call("GET", path, None, self._clock() + 60, params)
            items += page.get("data", [])
            if not page.get("has_more") or not page.get("last_id"):
                return items
            params = {**params, "after": str(page["last_id"])}

    # --- 応答 ---------------------------------------------------------------

    def answer(
        self,
        project: str,
        reference: dict[str, str],
        question: list[dict[str, Any]],
        *,
        previous: str | None,
        run: Run,
        max_tool_calls: int,
        max_output_tokens: int,
        uncounted: frozenset[str] = frozenset(),
    ) -> Answer:
        """質問に答える。ポータルの関数の呼び出しには、`run` の結果を返す。

        ポータルの関数を、`max_tool_calls` 回まで実行する。超えたら、いまある情報で答えるよう返す。
        `uncounted` の関数（調べるのではなく、答えを出すもの）は数えず、上限を超えた後も実行する。
        """
        loop = _Loop(deadline=self._clock() + TIMEOUT)
        limits = {"max_tool_calls": max_tool_calls, "max_output_tokens": max_output_tokens}
        body: dict[str, Any] = {"agent_reference": reference, "input": question, **limits}
        if previous:
            body["previous_response_id"] = previous
        path = f"/api/projects/{project}/openai/v1/responses"
        # 上限を超えた後に、もう一度だけ、答えをまとめる機会を渡す。
        # 答えを出す関数を呼ぶ回の分も足す。
        for _ in range(max_tool_calls + 2 + (ANSWERING_ROUNDS if uncounted else 0)):
            response = self._respond(path, body, loop)
            calls = [item for item in response.get("output", []) if item["type"] == "function_call"]
            if not calls:
                return Answer(_text(response), response["id"], loop.usage, tuple(loop.tools))
            outputs = []
            for call in calls:
                counted = call["name"] not in uncounted
                if counted:
                    loop.calls += 1
                output, failed = self._run(run, call, counted and loop.calls > max_tool_calls)
                loop.tools.append(ToolCall(call["name"], "portal", failed))
                outputs.append(
                    {"type": "function_call_output", "call_id": call["call_id"], "output": output}
                )
            body = {
                "agent_reference": reference,
                "input": outputs,
                "previous_response_id": response["id"],
                **limits,
            }
        raise FoundryError("答えをまとめられませんでした", usage=loop.usage)

    def _respond(self, path: str, body: dict[str, Any], loop: _Loop) -> dict[str, Any]:
        try:
            response = self._call("POST", path, body, loop.deadline)
        except FoundryError as error:
            error.usage = loop.usage
            raise
        loop.usage += Usage.of(response)
        for item in response.get("output", []):
            if item["type"] == "mcp_call":
                loop.tools.append(
                    ToolCall(
                        item.get("name", ""), item.get("server_label", ""), bool(item.get("error"))
                    )
                )
        details = response.get("incomplete_details") or {}
        if details.get("reason") == "content_filter":
            raise Blocked("コンテンツフィルターが止めました", usage=loop.usage)
        if response.get("status") == "failed":
            error = response.get("error") or {}
            raise FoundryError(f"応答が失敗しました: {error.get('code', '')}", usage=loop.usage)
        return response

    @staticmethod
    def _run(run: Run, call: dict[str, Any], over: bool) -> tuple[str, bool]:
        if over:
            text = "ツールの呼び出しの上限に達しました。いまある情報で、答えをまとめてください。"
            return json.dumps({"error": text}, ensure_ascii=False), True
        try:
            arguments = json.loads(call.get("arguments") or "{}")
        except ValueError:
            arguments = None
        if not isinstance(arguments, dict):
            return json.dumps({"error": "引数が JSON のオブジェクトではありません"}), True
        try:
            return run(call["name"], arguments), False
        except Exception:
            # 中身（利用者の情報を含むかもしれない）は返さない。何が起きたかは、記録に残す。
            log.exception("ポータルのツール %s が失敗", call["name"])
            text = "ツールを実行できませんでした。ほかの方法で答えてください。"
            return json.dumps({"error": text}, ensure_ascii=False), True

    # --- 通信 ---------------------------------------------------------------

    def _call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        deadline: float,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        for attempt in range(1, ATTEMPTS + 1):
            left = deadline - self._clock()
            if left <= 0:
                raise FoundryError("時間内に答えが出ませんでした", status=504)
            # 期限の 5 分前に取り直す。
            if self._token is None or self._token.expires_on - time.time() < 300:
                self._token = self._credential.get_token(FOUNDRY_SCOPE)
            try:
                response = self._http.request(
                    method,
                    path,
                    params={**_api_version(path), **(params or {})},
                    json=body,
                    headers={"Authorization": f"Bearer {self._token.token}"},
                    timeout=left,
                )
            except httpx.TimeoutException:
                raise FoundryError("時間内に答えが出ませんでした", status=504) from None
            except httpx.TransportError as error:
                raise FoundryError(f"Foundry につながりません: {type(error).__name__}") from None
            if response.status_code in RETRY_STATUS and attempt < ATTEMPTS:
                self._sleep(2.0**attempt)
                continue
            if response.is_error:
                raise _error(response)
            found: dict[str, Any] = response.json()
            return found
        raise AssertionError("ここには来ない")


def _api_version(path: str) -> dict[str, str]:
    """エージェントの API には版を付ける。応答の API（`/openai/v1/`）は、版を付けると断られる。"""
    return {} if "/openai/v1/" in path else {"api-version": AGENTS_API}


def _error(response: httpx.Response) -> FoundryError:
    try:
        error = response.json().get("error") or {}
    except ValueError:
        error = {}
    code = str(error.get("code") or "")
    # 本文は、記録にだけ残す（利用者の質問の写しが入ることがある）。
    log.warning(
        "Foundry: %s %s -> %s %s",
        response.request.method,
        response.request.url.path,
        response.status_code,
        code,
    )
    if response.status_code == 429:
        return Crowded("混み合っています", status=429)
    if code == "content_filter" or "ResponsibleAIPolicyViolation" in response.text:
        return Blocked("コンテンツフィルターが止めました", status=response.status_code)
    if response.status_code == 404 and "/agents/" in response.request.url.path:
        return NoProject("エージェントの置き場所がありません", status=404)
    return FoundryError(f"Foundry が断りました: {response.status_code} {code}", status=502)


def _text(response: Mapping[str, Any]) -> str:
    """答えの文。最後の答え（`final_answer`）があれば、それだけ。"""
    messages = [item for item in response.get("output", []) if item["type"] == "message"]
    final = [item for item in messages if item.get("phase") == "final_answer"] or messages
    return "\n\n".join(
        part.get("text", "")
        for item in final
        for part in item.get("content", [])
        if part.get("type") == "output_text"
    ).strip()
