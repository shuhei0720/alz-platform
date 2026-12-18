"""ポータルの記録（テーブル）。"""

from __future__ import annotations

import json

import httpx
import pytest

from alzportal import demo
from alzportal.records import TABLE_API, Records, RecordsError

TANAKA = demo.BY_KEY["tanaka"].principal
SATO = demo.BY_KEY["sato"].principal


@pytest.mark.req("FR-PRT-08")
def test_events_are_kept_and_read_newest_first(table: demo.DemoTable) -> None:
    now = [1_800_000_000.0]
    records = Records(
        table.URL,
        "records",
        demo.DemoCredential(),
        transport=table.transport(),
        clock=lambda: now[0],
    )
    table.rows.clear()

    records.add_event(TANAKA, "deploy", "11111111")
    now[0] += 60
    records.add_event(SATO, "destroy", "22222222")

    newest, oldest = records.events()
    assert (newest.who, newest.what, newest.target) == ("佐藤 花子", "destroy", "22222222")
    assert (oldest.who, oldest.what, oldest.target) == ("田中 恵", "deploy", "11111111")
    assert newest.at == "2027-01-15T08:01:00+00:00"
    # だれの操作かは、名前が変わっても追えるように、ID でも残す。
    assert table.rows[0]["WhoId"] == TANAKA.object_id


def test_two_events_in_the_same_moment_are_both_kept(table: demo.DemoTable) -> None:
    records = Records(
        table.URL, "records", demo.DemoCredential(), transport=table.transport(), clock=lambda: 1.0
    )
    table.rows.clear()

    records.add_event(TANAKA, "deploy", "1")
    records.add_event(TANAKA, "deploy", "2")

    assert len({row["RowKey"] for row in table.rows}) == 2


@pytest.mark.req("NFR-SEC-01")
def test_requests_carry_the_identity_token_and_the_api_version() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"value": []})

    records = Records(
        "https://account.table.core.windows.net",
        "records",
        demo.DemoCredential(),
        transport=httpx.MockTransport(handle),
    )

    assert records.events(limit=5) == []

    (request,) = seen
    assert request.url.path == "/records()"
    assert request.url.params["$top"] == "5"
    assert request.headers["Authorization"] == "Bearer demo"
    assert request.headers["x-ms-version"] == TABLE_API
    assert request.headers["Accept"] == "application/json;odata=nometadata"


@pytest.mark.req("FR-PRT-08")
def test_failure_does_not_repeat_what_was_being_written() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"echo": json.loads(request.content)})

    records = Records(
        "https://account.table.core.windows.net",
        "records",
        demo.DemoCredential(),
        transport=httpx.MockTransport(handle),
    )

    with pytest.raises(RecordsError) as raised:
        records.add_event(TANAKA, "deploy", "1")

    assert str(raised.value) == "POST /records -> 403"
