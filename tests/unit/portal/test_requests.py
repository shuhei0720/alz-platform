"""申請。記録、PR、進み具合、承認、差し戻し、取り下げ、問い合わせ。"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import httpx
import pytest

from alzkit import config
from alzkit.arm import ArmError
from alzportal import demo
from alzportal.forms import Forms, Invalid
from alzportal.github import GitHubApp, GitHubError
from alzportal.records import REQUEST, Records
from alzportal.requests import (
    ANSWERED,
    APPLY_FAILED,
    APPLYING,
    CHECK_FAILED,
    CHECKING,
    DONE,
    NOT_SENT,
    OPEN,
    REJECTED,
    WAITING,
    WITHDRAWN,
    Refused,
    Requests,
)

from .conftest import PORTAL_URL

SATO = demo.BY_KEY["sato"].principal
SUZUKI = demo.BY_KEY["suzuki"].principal
TANAKA = demo.BY_KEY["tanaka"].principal
YAMADA = demo.BY_KEY["yamada"].principal

REASON = "月末のバッチ処理のために、サブネットを 1 つ足したい。"
SALES_FILE = "config/landing-zones/sales-portal.yaml"
GROWN = {
    "networks": {
        "japaneast": {
            "size": 24,
            "subnets": [
                {"name": "snet-app", "size": 26},
                {"name": "snet-data", "size": 27},
                {"name": "snet-batch", "size": 27},
            ],
        }
    }
}
NEW = {
    "name": "press-site",
    "display_name": "広報サイト",
    "owner": "yamada@example.com",
    "management_group": "online",
    "subscription_id": "aaaaaaaa-0000-4000-8000-000000000009",
    "budget": 20000,
    "access": [{"principal_id": YAMADA.object_id, "principal_type": "User", "role": "owner"}],
}


@pytest.fixture(autouse=True)
def ready(hub: demo.DemoGitHub, vault: demo.DemoVault) -> None:
    """初期設定が済んでいる（App があり、インストールしてあり、鍵がある）。"""
    hub.exists = hub.installed = True
    tags = {"app_id": str(hub.APP_ID), "slug": hub.SLUG}
    vault.key = {"key": demo.jwk(hub.key), "tags": tags}


@pytest.fixture
def later(hub: demo.DemoGitHub) -> Any:
    """見本の GitHub の時計を、検査 1 つ分ずつ進める。"""
    now = [time.time()]
    hub.clock = lambda: now[0]

    def advance(steps: float) -> None:
        now[0] += steps * demo.PACE

    return advance


def _grow(requests: Requests) -> str:
    return requests.submit(SATO, "network", "sales-portal", GROWN, REASON).id


@pytest.mark.req("FR-PRT-03")
def test_form_starts_from_the_definition_on_main(requests: Requests, hub: demo.DemoGitHub) -> None:
    form = requests.form("network", "sales-portal")

    assert form["value"] == {"networks": demo.LANDING_ZONES["sales-portal"]["networks"]}
    assert list(form["schema"]["properties"]) == ["networks"]
    # 新しい払い出しは、空から始める。
    assert requests.form("subscription")["value"] == {}
    with pytest.raises(Refused, match="見つかりません"):
        requests.form("network", "no-such-zone")
    with pytest.raises(Refused, match="種類"):
        requests.form("firewall", "sales-portal")


@pytest.mark.req("FR-PRT-04", "FR-PRT-08", "FR-PRT-09")
def test_request_becomes_a_pull_request_that_names_nobody(
    requests: Requests, hub: demo.DemoGitHub, table: demo.DemoTable
) -> None:
    table.rows.clear()

    found = requests.submit(SATO, "network", "sales-portal", GROWN, f"  {REASON}  ")

    # すぐに PR になっている。変わるのは、この払い出しの定義だけ。
    (pull,) = hub.pulls.values()
    assert list(pull["changed"]) == [SALES_FILE]
    assert config.parse_yaml(pull["changed"][SALES_FILE]) == {
        **demo.LANDING_ZONES["sales-portal"],
        **GROWN,
    }
    assert pull["title"] == f"申請 {found.id}: VNet の払い出しと拡張（sales-portal）"
    # main は、承認まで変わらない。
    assert hub.definitions()["sales-portal"] == demo.LANDING_ZONES["sales-portal"]
    # だれが、なぜ、は、ポータルの記録にだけある。
    (row,) = table.rows
    assert (row["PartitionKey"], row["RowKey"]) == (REQUEST, found.id)
    assert (row["Who"], row["WhoId"], row["Reason"]) == ("佐藤 花子", SATO.object_id, REASON)
    assert row["Pull"] == pull["number"]
    assert (found.who, found.reason, found.state) == ("佐藤 花子", REASON, CHECKING)
    assert found.display_name == "営業ポータル"
    assert [(change.label, change.after) for change in found.changes] == [
        ("ネットワーク › japaneast › サブネット", "名前: snet-batch、大きさ: 27")
    ]


@pytest.mark.req("FR-PRT-08")
def test_github_is_told_only_the_number_and_the_change(
    requests: Requests, github: GitHubApp, hub: demo.DemoGitHub
) -> None:
    sent: list[httpx.Request] = []
    inner = hub.transport()

    def watch(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return inner.handle_request(request)

    github._http = httpx.Client(
        base_url=github._http.base_url, transport=httpx.MockTransport(watch)
    )

    found = requests.submit(SATO, "network", "sales-portal", GROWN, REASON)

    written = [request for request in sent if request.method in ("POST", "PUT", "PATCH")]
    assert len(written) >= 3
    everything = b" ".join(request.content for request in written).decode()
    (file,) = [request for request in written if request.method == "PUT"]
    everything += base64.b64decode(json.loads(file.content)["content"]).decode()
    # 定義には、責任者のメールアドレスが、はじめからある。申請者の名前と理由は、どこにも出ない。
    assert "佐藤" not in everything
    assert REASON not in everything
    assert found.id in everything
    assert f"{PORTAL_URL}/requests/{found.id}" in everything


@pytest.mark.req("FR-PRT-05", "FR-PRT-06")
def test_progress_follows_the_checks_the_approval_and_the_apply(
    requests: Requests, hub: demo.DemoGitHub, table: demo.DemoTable, later: Any
) -> None:
    applied: list[str] = []
    hub.on_applied = lambda name, definition: applied.append(name)
    number = _grow(requests)

    checking = requests.get(SATO, number)
    assert checking is not None
    assert checking.state == CHECKING
    assert [(check.name, check.state) for check in checking.checks] == [
        ("Static checks", "running"),
        ("Plan", "running"),
    ]
    # 検査が終わるまでは、承認できない。
    with pytest.raises(Refused, match="検査に通った"):
        requests.approve(TANAKA, number)

    later(5)
    waiting = requests.get(SATO, number)
    assert waiting is not None
    assert waiting.state == WAITING
    assert {check.state for check in waiting.checks} == {"passed"}
    assert waiting.url.endswith("/pull/101")

    approved = requests.approve(TANAKA, number)
    assert (approved.state, approved.decided_by) == (APPLYING, "田中 恵")
    # 承認は、PR のマージ。main が変わり、ブランチは消える。
    assert hub.definitions()["sales-portal"]["networks"] == GROWN["networks"]
    assert hub.branches == {}
    assert applied == []

    later(5)
    done = requests.get(SATO, number)
    assert done is not None
    assert done.state == DONE
    assert applied == ["sales-portal"]
    # 終わったことは、記録に書く。次からは、GitHub に聞かない。
    assert table.rows[-1]["Result"] == DONE
    hub.installed = False
    again = requests.get(SATO, number)
    assert again is not None
    assert again.state == DONE


@pytest.mark.req("FR-PRT-05")
def test_failed_checks_cannot_be_approved(
    requests: Requests, hub: demo.DemoGitHub, later: Any
) -> None:
    hub.checks_fail = True
    number = _grow(requests)
    later(5)

    found = requests.get(TANAKA, number)

    assert found is not None
    assert found.state == CHECK_FAILED
    assert {check.state for check in found.checks} == {"failed"}
    with pytest.raises(Refused, match="検査に通った"):
        requests.approve(TANAKA, number)
    assert hub.definitions()["sales-portal"] == demo.LANDING_ZONES["sales-portal"]
    # 差し戻しは、できる。
    assert requests.reject(TANAKA, number, "検査に通っていません。").state == REJECTED


@pytest.mark.req("FR-PRT-06")
def test_failed_apply_is_shown_with_the_run(
    requests: Requests, hub: demo.DemoGitHub, later: Any
) -> None:
    hub.apply_fails = True
    number = _grow(requests)
    later(5)
    requests.approve(TANAKA, number)
    later(5)

    found = requests.get(SATO, number)

    assert found is not None
    assert found.state == APPLY_FAILED
    # 開く先は、PR ではなく、失敗した実行。
    assert found.url.endswith("/actions")
    # やり直しが通れば、完了になる（GitHub に聞き続けている）。
    hub.apply_fails = False
    again = requests.get(SATO, number)
    assert again is not None
    assert again.state == DONE


@pytest.mark.req("FR-PRT-05", "FR-PRT-06")
def test_rejection_keeps_the_reason_and_closes_the_pull_request(
    requests: Requests, hub: demo.DemoGitHub, later: Any
) -> None:
    number = _grow(requests)
    later(5)

    with pytest.raises(Invalid):
        requests.reject(TANAKA, number, "  ")
    rejected = requests.reject(TANAKA, number, "サブネットの大きさを、見直してください。")

    assert rejected.state == REJECTED
    assert rejected.note == "サブネットの大きさを、見直してください。"
    assert rejected.decided_by == "田中 恵"
    assert hub.pulls[101]["state"] == "closed"
    assert hub.pulls[101]["merged"] is False
    assert hub.branches == {}
    assert hub.definitions()["sales-portal"] == demo.LANDING_ZONES["sales-portal"]
    # 決まった申請は、もう動かせない。
    for decide in (
        lambda: requests.approve(TANAKA, number),
        lambda: requests.reject(TANAKA, number, "もう一度、差し戻す。"),
        lambda: requests.withdraw(SATO, number),
    ):
        with pytest.raises(Refused, match="すでに決まっています"):
            decide()


def test_only_the_requester_withdraws(requests: Requests, hub: demo.DemoGitHub) -> None:
    number = _grow(requests)

    with pytest.raises(Refused, match="申請した人だけ"):
        requests.withdraw(TANAKA, number)
    withdrawn = requests.withdraw(SATO, number)

    assert withdrawn.state == WITHDRAWN
    assert hub.pulls[101]["state"] == "closed"
    # 取り下げたら、出し直せる。
    assert _grow(requests) != number


def test_one_request_at_a_time_for_a_landing_zone(requests: Requests, later: Any) -> None:
    number = _grow(requests)

    with pytest.raises(Refused, match="進行中の申請"):
        requests.submit(SATO, "budget", "sales-portal", {"budget": 50000}, REASON)
    # ほかの払い出しは、出せる。
    requests.submit(SUZUKI, "budget", "recruit-site", {"budget": 20000}, REASON)

    later(5)
    requests.approve(TANAKA, number)
    # 承認されたら、次を出せる（main のいまの定義から始まる）。
    following = requests.submit(SATO, "budget", "sales-portal", {"budget": 50000}, REASON)
    assert [change.label for change in following.changes] == ["月の予算"]


@pytest.mark.req("FR-PRT-07")
def test_requests_are_seen_by_their_requester_and_the_administrators(
    requests: Requests,
) -> None:
    number = _grow(requests)
    requests.submit(SUZUKI, "budget", "recruit-site", {"budget": 20000}, REASON)

    assert [found.id for found in requests.all(SATO)] == [number]
    assert len(requests.all(TANAKA)) == 2
    assert requests.all(YAMADA) == []
    assert requests.get(SUZUKI, number) is None
    assert requests.get(TANAKA, number) is not None
    assert requests.get(SATO, "../../etc") is None
    # 一覧には、変わるところと検査を入れない（開いたときに読む）。
    assert requests.all(SATO)[0].changes == []


def test_requests_are_listed_newest_first(
    github: GitHubApp, records: Records, forms: Forms
) -> None:
    now = [1_800_000_000.0]
    requests = Requests(github, records, forms, PORTAL_URL, remember=0, clock=lambda: now[0])
    first = requests.ask(SATO, "ひとつめ", "最初の問い合わせの本文です。")
    now[0] += 60
    second = requests.ask(SATO, "ふたつめ", "次の問い合わせの本文です。")

    assert [found.id for found in requests.all(SATO)] == [second.id, first.id]
    assert first.id.startswith("270115-")
    assert first.at == "2027-01-15T08:00:00+00:00"


@pytest.mark.req("FR-VND-01")
def test_new_subscription_is_a_new_file(
    requests: Requests, hub: demo.DemoGitHub, later: Any
) -> None:
    found = requests.submit(YAMADA, "subscription", "", NEW, REASON)

    assert (found.landing_zone, found.display_name) == ("press-site", "広報サイト")
    (pull,) = hub.pulls.values()
    assert list(pull["changed"]) == ["config/landing-zones/press-site.yaml"]
    assert "name" not in config.parse_yaml(pull["changed"]["config/landing-zones/press-site.yaml"])

    later(5)
    requests.approve(TANAKA, found.id)
    assert "press-site" in hub.definitions()
    # 同じ名前では、もう出せない。
    with pytest.raises(Invalid) as raised:
        requests.submit(YAMADA, "subscription", "", NEW, REASON)
    assert raised.value.problems == [
        {"location": "/name", "message": "同じ名前の払い出しが、すでにあります"}
    ]


def test_request_must_change_something_and_pass_the_checks(
    requests: Requests, hub: demo.DemoGitHub, table: demo.DemoTable
) -> None:
    table.rows.clear()
    same = {"networks": demo.LANDING_ZONES["sales-portal"]["networks"]}
    too_small = {"networks": {"japaneast": {"size": 28, "subnets": [{"name": "a1", "size": 26}]}}}

    for value, reason, location in (
        (same, REASON, ""),
        (too_small, REASON, "/networks/japaneast/subnets"),
        (GROWN, "短い", "/reason"),
        ({"networks": {"japaneast": {"size": 99}}}, REASON, "/networks/japaneast/size"),
    ):
        with pytest.raises(Invalid) as raised:
            requests.submit(SATO, "network", "sales-portal", value, reason)
        assert [problem["location"] for problem in raised.value.problems] == [location]
    # フォームの分と、理由の分は、まとめて知らせる。
    with pytest.raises(Invalid) as raised:
        requests.submit(SATO, "budget", "sales-portal", {"budget": 0}, "")
    assert [problem["location"] for problem in raised.value.problems] == ["/budget", "/reason"]
    # 直すところがある申請は、記録にも GitHub にも残らない。
    assert table.rows == []
    assert hub.pulls == {}


@pytest.mark.req("FR-PRT-02")
def test_retirement_is_requested_and_taken_back_with_one_switch(
    requests: Requests, hub: demo.DemoGitHub, later: Any
) -> None:
    """廃止は、定義に印を付ける申請。戻すときは、印を外す申請。"""
    found = requests.submit(SATO, "retire", "sales-portal", {"decommissioned": True}, REASON)

    (pull,) = hub.pulls.values()
    assert config.parse_yaml(pull["changed"][SALES_FILE]) == {
        **demo.LANDING_ZONES["sales-portal"],
        "decommissioned": True,
    }
    assert [(change.label, change.after) for change in found.changes] == [("廃止", "する")]
    later(10)
    requests.approve(TANAKA, found.id)
    later(10)
    assert requests.get(SATO, found.id).state == DONE

    assert requests.form("retire", "sales-portal")["value"] == {"decommissioned": True}
    # 印を付けたままでは、変わるところがない。
    with pytest.raises(Invalid):
        requests.submit(SATO, "retire", "sales-portal", {"decommissioned": True}, REASON)
    back = requests.submit(SATO, "retire", "sales-portal", {}, REASON)
    assert [(change.label, change.before, change.after) for change in back.changes] == [
        ("廃止", "する", "")
    ]


def test_request_that_could_not_be_sent_is_kept_and_does_not_block(
    requests: Requests, hub: demo.DemoGitHub, table: demo.DemoTable
) -> None:
    table.rows.clear()
    inner = hub._repo

    def broken(request: httpx.Request, path: str) -> httpx.Response:
        if path == "/pulls":
            return httpx.Response(500, json={"message": "Server Error"})
        return inner(request, path)

    hub._repo = broken  # type: ignore[method-assign]

    with pytest.raises(GitHubError):
        _grow(requests)

    (row,) = table.rows
    assert row["Decision"] == NOT_SENT
    (found,) = requests.all(SATO)
    assert found.state == NOT_SENT
    # 作りかけのブランチは、残さない。
    assert hub.branches == {}
    # 直ったら、出し直せる。
    hub._repo = inner  # type: ignore[method-assign]
    assert requests.get(SATO, _grow(requests)) is not None


def test_nothing_is_kept_when_github_cannot_be_read(
    requests: Requests, hub: demo.DemoGitHub, table: demo.DemoTable
) -> None:
    table.rows.clear()
    hub.installed = False

    with pytest.raises(GitHubError):
        _grow(requests)

    assert table.rows == []


def test_approval_that_cannot_merge_changes_nothing(
    requests: Requests, hub: demo.DemoGitHub, table: demo.DemoTable, later: Any
) -> None:
    number = _grow(requests)
    later(5)
    inner = hub._repo

    def conflict(request: httpx.Request, path: str) -> httpx.Response:
        if path.endswith("/merge"):
            return httpx.Response(405, json={"message": "Pull Request is not mergeable"})
        return inner(request, path)

    hub._repo = conflict  # type: ignore[method-assign]

    with pytest.raises(Refused, match="マージできませんでした"):
        requests.approve(TANAKA, number)

    found = requests.get(TANAKA, number)
    assert found is not None
    assert (found.state, found.decided_by) == (WAITING, "")
    assert hub.definitions()["sales-portal"] == demo.LANDING_ZONES["sales-portal"]
    # 差し戻して、出し直してもらえる。
    assert requests.reject(TANAKA, number, "ほかの変更と重なりました。").state == REJECTED


def test_pull_request_closed_on_github_counts_as_rejected(
    requests: Requests, hub: demo.DemoGitHub, table: demo.DemoTable
) -> None:
    number = _grow(requests)
    hub.pulls[101]["state"] = "closed"

    found = requests.get(SATO, number)

    assert found is not None
    assert found.state == REJECTED
    assert "GitHub" in found.note
    assert table.rows[-1]["Decision"] == REJECTED
    # 次の申請を、止めない。
    assert _grow(requests) != number


@pytest.mark.req("FR-PRT-02", "FR-PRT-08")
def test_inquiry_is_kept_in_the_portal_and_answered_by_an_administrator(
    requests: Requests, hub: demo.DemoGitHub
) -> None:
    with pytest.raises(Invalid) as raised:
        requests.ask(SATO, "あ", "短い")
    assert [problem["location"] for problem in raised.value.problems] == ["/subject", "/body"]

    asked = requests.ask(
        SATO, "ExpressRoute を使いたい", "オンプレミスとつなぐ方法を、教えてください。"
    )

    assert (asked.kind, asked.title, asked.state) == ("inquiry", "問い合わせ", OPEN)
    assert (asked.display_name, asked.landing_zone) == ("ExpressRoute を使いたい", "")
    assert asked.reason == "オンプレミスとつなぐ方法を、教えてください。"
    # GitHub には、何も出さない。
    assert hub.pulls == {} and hub.branches == {}
    # 問い合わせは、申請を止めない。承認や取り下げの相手でもない。
    _grow(requests)
    with pytest.raises(Refused):
        requests.approve(TANAKA, asked.id)
    with pytest.raises(Refused):
        requests.withdraw(SATO, asked.id)

    answered = requests.answer(TANAKA, asked.id, "接続用のサブスクリプションに、回線を用意します。")

    assert (answered.state, answered.decided_by) == (ANSWERED, "田中 恵")
    assert answered.note == "接続用のサブスクリプションに、回線を用意します。"
    seen = requests.get(SATO, asked.id)
    assert seen is not None
    assert seen.note == answered.note


# --- アドレスの空き ---------------------------------------------------------


@pytest.mark.req("FR-PRT-28")
def test_network_form_tells_how_large_a_network_can_be_given(requests: Requests) -> None:
    regions = requests.form("network", "sales-portal")["schema"]["properties"]["networks"]

    east = regions["properties"]["japaneast"]["properties"]["size"]["description"]
    west = regions["properties"]["japanwest"]["properties"]["size"]["description"]
    assert east.endswith("いま払い出せるのは、/19（アドレス 8,192 個）まで。")
    assert west.endswith("いま払い出せるのは、/18（アドレス 16,384 個）まで。")
    # ほかの種類のフォームは、空きを読まない。
    assert "networks" not in requests.form("budget", "sales-portal")["schema"]["properties"]


@pytest.mark.req("FR-PRT-28")
def test_network_larger_than_the_free_room_is_refused_before_the_pull_request(
    requests: Requests, hub: demo.DemoGitHub, azure: demo.DemoAzure
) -> None:
    # japanwest の払い出し用のプールを、小さい空きしか残らないようにする。
    room = {
        "japaneast": {"name": "east", "available": 8192, "largest": 19},
        "japanwest": {"name": "west", "available": 256, "largest": 24},
    }
    requests._room_of = lambda: room
    wanted = {"networks": {**GROWN["networks"], "japanwest": {"size": 22}}}

    with pytest.raises(Invalid) as caught:
        requests.submit(SATO, "network", "sales-portal", wanted, REASON)

    assert caught.value.problems == [
        {
            "location": "/networks/japanwest/size",
            "message": "空きが足りません。いま払い出せるのは、/24（アドレス 256 個）まで",
        }
    ]
    assert hub.pulls == {}
    # 空きに入る大きさなら、通る。もうある VNet（japaneast）は、空きと比べない。
    room["japaneast"]["largest"] = 28
    wanted["networks"]["japanwest"]["size"] = 24
    assert requests.submit(SATO, "network", "sales-portal", wanted, REASON).url


@pytest.mark.req("FR-PRT-28")
def test_request_goes_on_when_the_free_room_cannot_be_read(requests: Requests) -> None:
    def broken() -> dict[str, Any]:
        asked = httpx.Request("POST", "https://management.azure.com/x/getPoolUsage")
        raise ArmError(httpx.Response(403, json={"error": {"code": "Denied"}}, request=asked))

    requests._room_of = broken
    wanted = {"networks": {**GROWN["networks"], "japanwest": {"size": 24}}}

    form = requests.form("network", "sales-portal")
    found = requests.submit(SATO, "network", "sales-portal", wanted, REASON)

    size = form["schema"]["properties"]["networks"]["properties"]["japanwest"]["properties"]["size"]
    assert "いま払い出せるのは" not in size["description"]
    # 空きが足りるかは、パイプラインが確かめる。
    assert found.url
