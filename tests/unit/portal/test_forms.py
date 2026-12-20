"""申請のフォームと、払い出しの定義の読み書き。"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from alzkit import config
from alzkit.config import Platform
from alzkit.paths import RepoPaths
from alzportal import demo
from alzportal.forms import KINDS, Change, Forms, Invalid, path

KIND = {kind.key: kind for kind in KINDS}
NETWORK = KIND["network"]
SALES = demo.LANDING_ZONES["sales-portal"]


def _refs(node: Any) -> list[str]:
    if isinstance(node, dict):
        return [key for key in node if key in ("$ref", "$defs")] + [
            found for item in node.values() for found in _refs(item)
        ]
    if isinstance(node, list):
        return [found for item in node for found in _refs(item)]
    return []


@pytest.mark.req("FR-PRT-03")
def test_form_is_the_part_of_the_schema_the_request_may_change(
    forms: Forms, repo: RepoPaths
) -> None:
    def read(name: str) -> dict[str, Any]:
        found: dict[str, Any] = json.loads((repo.schemas / name).read_text(encoding="utf-8"))
        return found

    whole = read("landing-zone.schema.json")
    schemas = {
        "landing_zone": whole,
        "platform": read("settings.schema.json"),
        "team": read("team.schema.json"),
    }

    for kind in KINDS:
        form = forms.schema(kind)
        if kind.account:
            # アカウントの申請は、ファイルを変えない。フォームは、ポータルが決める。
            assert set(form["properties"]) == set(form["required"]) == set(kind.fields)
            continue
        names = set(form["properties"]) - {"name"}
        assert names == set(kind.fields)
        assert names <= set(schemas[kind.target]["properties"])
        # 画面は、参照をたどらない。
        assert _refs(form) == []
    budget = forms.schema(KIND["budget"])
    assert budget["required"] == ["budget"]
    assert budget["properties"]["budget"]["title"] == whole["properties"]["budget"]["title"]


@pytest.mark.req("FR-PRT-03")
def test_networks_are_offered_for_the_regions_of_the_platform(
    forms: Forms, platform: Platform
) -> None:
    networks = forms.schema(KIND["network"])["properties"]["networks"]

    assert list(networks["properties"]) == list(platform.regions)
    assert networks["additionalProperties"] is False
    assert networks["properties"]["japaneast"]["required"] == ["size"]


@pytest.mark.req("FR-PRT-03", "FR-VND-01")
def test_new_subscription_asks_for_a_name_and_an_existing_subscription_without_billing(
    repo: RepoPaths, platform: Platform
) -> None:
    without = Forms(repo, replace(platform, billing_scope=None)).schema(KIND["subscription"])
    billed = Forms(repo, replace(platform, billing_scope="/providers/Microsoft.Billing/x")).schema(
        KIND["subscription"]
    )

    assert next(iter(without["properties"])) == "name"
    assert without["properties"]["name"]["pattern"] == config.LANDING_ZONE_NAME
    assert "subscription_id" in without["required"]
    # 課金の設定がある基盤では、書かなければ、新しく作る。
    assert "subscription_id" not in billed["required"]
    assert "name" in billed["required"]


def test_blank_fields_count_as_not_written(forms: Forms) -> None:
    sent = {
        "networks": {
            "japaneast": {"size": 24, "subnets": []},
            "japanwest": {"size": None, "subnets": []},
        }
    }

    assert forms.accepted(KIND["network"], sent) == {"networks": {"japaneast": {"size": 24}}}
    # 「有料のプランなし」は、書かないのとは違う。
    assert forms.accepted(KIND["defender"], {"defender_plans": []}) == {"defender_plans": []}
    assert forms.accepted(KIND["defender"], {}) == {}
    # 適用除外は、1 つもなければ、書かない。
    assert forms.accepted(KIND["exemption"], {"exemptions": []}) == {}
    # 廃止は、「する」のときだけ書く。
    assert forms.accepted(KIND["retire"], {"decommissioned": True}) == {"decommissioned": True}
    assert forms.accepted(KIND["retire"], {"decommissioned": False}) == {}


def test_problems_point_at_the_field(forms: Forms) -> None:
    sent = {
        "budget": 0,
        "access": [{"principal_id": "だれか", "principal_type": "User"}],
        "extra": "x",
    }

    with pytest.raises(Invalid) as raised:
        forms.accepted(KIND["subscription"], sent)

    found = {problem["location"]: problem["message"] for problem in raised.value.problems}
    assert found["/budget"] == "小さすぎます"
    assert found["/access/0/principal_id"] == "形が合っていません"
    assert found["/access/0/role"] == "入力が要ります"
    assert found["/name"] == "入力が要ります"
    assert found["/display_name"] == "入力が要ります"
    assert found[""] == "ここに書けない項目があります"


def test_exemption_for_one_resource_needs_its_resource_group(forms: Forms) -> None:
    exemption = {
        "name": "one-disk",
        "assignment": "landingzones/Enforce-Encrypt-CMK0",
        "category": "waiver",
        "reason": "検証用のディスクで、守るデータを置かない。",
        "expires": "2099-01-01",
        "resource": "Microsoft.Compute/disks/disk-1",
    }

    with pytest.raises(Invalid) as raised:
        forms.accepted(KIND["exemption"], {"exemptions": [exemption]})

    assert raised.value.problems == [
        {"location": "/exemptions/0/resource_group", "message": "入力が要ります"}
    ]


def test_request_replaces_only_its_own_fields(forms: Forms) -> None:
    grown = {"japaneast": {"size": 24, "subnets": [{"name": "snet-app", "size": 26}]}}

    merged = forms.merged(KIND["network"], SALES, {"networks": grown})

    assert merged == {**SALES, "networks": grown}
    # スキーマの順に並べる。だれが書いても、同じファイルになる。
    assert list(merged) == [
        "display_name",
        "owner",
        "management_group",
        "subscription_id",
        "budget",
        "access",
        "networks",
        "private_dns_zones",
        "firewall_rules",
        "exemptions",
        "purchases",
    ]
    # 書かなかった項目は、定義から消える（VNet をやめる、既定に戻す）。
    assert "networks" not in forms.merged(KIND["network"], SALES, {})
    assert forms.merged(KIND["budget"], SALES, {"budget": 1})["access"] == SALES["access"]


@pytest.mark.req("FR-PRT-03", "FR-PRT-04")
def test_definition_passes_the_same_checks_as_ci(forms: Forms, repo: RepoPaths) -> None:
    assert forms.problems(NETWORK, "sales-portal", SALES) == []

    too_small = {"japaneast": {"size": 28, "subnets": [{"name": "snet-app", "size": 26}]}}
    # 適用除外（移した先に掛からない割り当てを指す）、カスタムの DNS ゾーンとファイアウォールの
    # ルール（sandbox には作れない）は、外しておく。
    left_out = ("exemptions", "private_dns_zones", "firewall_rules")
    sandbox = {key: value for key, value in SALES.items() if key not in left_out}
    sandbox["management_group"] = "sandbox"
    existing = config.read_yaml(repo.config / "landing-zones" / "sales-portal.yaml")
    taken = {**demo.LANDING_ZONES["data-lab"], "subscription_id": existing["subscription_id"]}

    assert [
        problem["location"]
        for problem in forms.problems(NETWORK, "sales-portal", {**SALES, "networks": too_small})
    ] == ["/networks/japaneast/subnets"]
    assert forms.problems(NETWORK, "sales-portal", sandbox) == [
        {"location": "/networks", "message": "sandbox には VNet を払い出せません"}
    ]
    # ほかの払い出しとの重なりも、見つける（配布物に入っている定義と比べる）。
    assert forms.problems(NETWORK, "data-lab", demo.LANDING_ZONES["data-lab"]) == []
    (overlap,) = forms.problems(NETWORK, "data-lab", taken)
    assert overlap["location"] == ""
    assert overlap["message"].startswith("config/landing-zones/sales-portal.yaml: ")
    assert overlap["message"].endswith("と同じサブスクリプションです")


def test_file_reads_back_as_the_same_definition(forms: Forms) -> None:
    text = forms.render(NETWORK, SALES)

    assert text.startswith("# 払い出しの定義。ポータルの申請で書いた。")
    assert config.parse_yaml(text) == SALES
    assert "営業ポータル" in text
    assert list(config.parse_yaml(text)) == list(SALES)
    assert path(NETWORK, "sales-portal") == "config/landing-zones/sales-portal.yaml"


@pytest.mark.req("FR-PRT-06")
def test_changes_are_told_in_the_words_of_the_form(forms: Forms) -> None:
    grown = {
        "japaneast": {
            "size": 24,
            "subnets": [{"name": "snet-app", "size": 26}, {"name": "snet-batch", "size": 27}],
        },
        "japanwest": {"size": 26},
    }

    assert forms.changes(KIND["network"], SALES, {**SALES, "networks": grown}) == [
        Change("ネットワーク › japaneast › サブネット", "名前: snet-data、大きさ: 27", ""),
        Change("ネットワーク › japaneast › サブネット", "", "名前: snet-batch、大きさ: 27"),
        Change("ネットワーク › japanwest › VNet の大きさ", "", "26"),
    ]
    assert forms.changes(KIND["budget"], SALES, {**SALES, "budget": 50000}) == [
        Change("月の予算", "30000", "50000")
    ]
    assert forms.changes(KIND["defender"], SALES, {**SALES, "defender_plans": []}) == [
        Change("Defender for Cloud のプラン", "", "なし")
    ]
    assert forms.changes(KIND["retire"], SALES, {**SALES, "decommissioned": True}) == [
        Change("廃止", "", "する")
    ]
    # 表示名と責任者は、2 つだけを変える。ほかの項目は、フォームに出ない。
    renamed = {**SALES, "display_name": "営業サイト", "owner": "suzuki@example.com"}
    assert forms.changes(KIND["details"], SALES, renamed) == [
        Change("表示名", "営業ポータル", "営業サイト"),
        Change("責任者", SALES["owner"], "suzuki@example.com"),
    ]
    assert forms.merged(KIND["details"], SALES, renamed)["budget"] == SALES["budget"]
    # 新しい払い出しでは、書いたものが、すべて「足す」になる。
    new = forms.changes(KIND["subscription"], None, demo.LANDING_ZONES["recruit-site"])
    assert Change("表示名", "", "採用サイト") in new
    assert all(change.before == "" for change in new)


@pytest.mark.req("FR-PRT-27")
def test_settings_file_is_kept_in_the_form_the_portal_writes(forms: Forms, repo: RepoPaths) -> None:
    """設定ファイルは、ポータルが書く形のまま置いてあること。

    申請の PR の差分に、申請と関係のない行（並び、空行、コメント）が出ない。
    """
    file = repo.config / config.SETTINGS_FILE

    assert forms.render(KIND["settings"], config.read_yaml(file)) == file.read_text(
        encoding="utf-8"
    )


@pytest.mark.req("FR-PRT-03")
def test_one_of_several_ways_is_asked_for_in_words(forms: Forms) -> None:
    """どれか 1 つだけを書く項目（チームかアプリか相手の ID か）の問題は、項目の名前で知らせる。

    2 つのうちの一方（GitHub かマネージド ID か）は、test_team_requests で確かめる。
    """
    neither = {"access": [{"role": "owner"}]}

    with pytest.raises(Invalid) as invalid:
        forms.accepted(KIND["access"], neither)

    assert invalid.value.problems == [
        {
            "location": "/access/0",
            "message": "「チーム」か、「アプリ」か、「オブジェクト ID」と「相手の種類」の、"
            "どれか 1 つを書いてください",
        }
    ]


@pytest.mark.req("FR-PRT-03", "FR-IAM-08")
def test_access_offers_the_defined_teams_and_their_applications(forms: Forms) -> None:
    """使う人のチームとアプリは、定義のあるものから選ぶ。チームとアプリの表示名を添える。"""
    item = forms.schema(KIND["access"])["properties"]["access"]["items"]["properties"]

    assert item["team"]["enum"] == ["recruit", "sales-portal"]
    assert item["application"]["enum"] == ["sales-portal/web"]
    assert item["application"]["x-labels"] == {
        "sales-portal/web": "営業ポータルの開発チーム の 営業ポータル（sales-portal/web）"
    }
    web = {"application": "sales-portal/web", "role": "contributor"}
    assert forms.accepted(KIND["access"], {"access": [web]}) == {"access": [web]}
    # 定義にないアプリは、選べない。
    with pytest.raises(Invalid) as invalid:
        forms.accepted(KIND["access"], {"access": [{**web, "application": "recruit/web"}]})
    assert [problem["location"] for problem in invalid.value.problems] == ["/access/0/application"]
