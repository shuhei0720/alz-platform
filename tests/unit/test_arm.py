from __future__ import annotations

import json
import time
from dataclasses import dataclass

import httpx
import pytest

from alzkit.arm import ArmClient, ArmError


@dataclass
class Token:
    token: str
    expires_on: int


class Credential:
    def __init__(self, lifetime: int = 3600) -> None:
        self.calls = 0
        self.lifetime = lifetime

    def get_token(self, *scopes: str) -> Token:
        assert scopes == ("https://management.azure.com/.default",)
        self.calls += 1
        return Token(f"token-{self.calls}", int(time.time()) + self.lifetime)


def _client(
    handler, credential: Credential | None = None, sleeps: list[float] | None = None
) -> ArmClient:
    return ArmClient(
        credential or Credential(),
        transport=httpx.MockTransport(handler),
        sleep=(sleeps if sleeps is not None else []).append,
    )


def test_get_sends_token_and_api_version() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"name": "alz"})

    result = _client(handler).get(
        "/providers/Microsoft.Management/managementGroups/alz", "2023-04-01"
    )

    assert result == {"name": "alz"}
    assert seen[0].method == "GET"
    assert seen[0].url.host == "management.azure.com"
    assert seen[0].url.params["api-version"] == "2023-04-01"
    assert seen[0].headers["Authorization"] == "Bearer token-1"


def test_get_or_none_returns_none_only_for_404() -> None:
    status = {"value": 404}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status["value"], json={"error": {"code": "SomeCode"}})

    client = _client(handler)
    assert client.get_or_none("/x", "2020-01-01") is None

    status["value"] = 403
    with pytest.raises(ArmError) as raised:
        client.get_or_none("/x", "2020-01-01")
    assert raised.value.status_code == 403
    assert raised.value.code == "SomeCode"


def test_list_follows_next_link() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "page" not in request.url.params:
            next_link = "https://management.azure.com/subscriptions?api-version=2022-12-01&page=2"
            return httpx.Response(200, json={"value": [{"id": 1}], "nextLink": next_link})
        return httpx.Response(200, json={"value": [{"id": 2}]})

    assert list(_client(handler).list("/subscriptions", "2022-12-01")) == [{"id": 1}, {"id": 2}]


def test_throttled_request_is_retried_after_the_advised_delay() -> None:
    responses = [
        httpx.Response(429, headers={"Retry-After": "7"}),
        httpx.Response(503),
        httpx.Response(200, json={"ok": True}),
    ]
    sleeps: list[float] = []

    result = _client(lambda request: responses.pop(0), sleeps=sleeps).get("/x", "2020-01-01")

    assert result == {"ok": True}
    assert sleeps == [7.0, 4.0]


def test_retries_stop_at_the_limit() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(503)

    with pytest.raises(ArmError):
        _client(handler).get("/x", "2020-01-01")
    assert calls["count"] == 5


def test_client_errors_are_not_retried() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(403, text="not json")

    with pytest.raises(ArmError) as raised:
        _client(handler).get("/x", "2020-01-01")
    assert calls["count"] == 1
    assert raised.value.code == ""


def test_graph_pages_with_skip_token_and_scopes() -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if "$skipToken" not in body["options"]:
            return httpx.Response(200, json={"data": [{"n": 1}], "$skipToken": "next"})
        return httpx.Response(200, json={"data": [{"n": 2}]})

    rows = _client(handler).graph("resources | project n", management_groups=["alz"])

    assert rows == [{"n": 1}, {"n": 2}]
    assert bodies[0]["managementGroups"] == ["alz"]
    assert bodies[0]["options"] == {"resultFormat": "objectArray"}
    assert bodies[1]["options"]["$skipToken"] == "next"
    assert "subscriptions" not in bodies[0]


def test_token_is_reused_until_close_to_expiry() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    fresh = Credential(lifetime=3600)
    client = _client(handler, fresh)
    client.get("/x", "2020-01-01")
    client.get("/x", "2020-01-01")
    assert fresh.calls == 1

    expiring = Credential(lifetime=60)
    client = _client(handler, expiring)
    client.get("/x", "2020-01-01")
    client.get("/x", "2020-01-01")
    assert expiring.calls == 2
