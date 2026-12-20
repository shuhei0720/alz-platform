from __future__ import annotations

import json
import re

import httpx
import pytest

from alzkit import amba, config
from alzkit.arm import ArmWriter
from alzkit.paths import RepoPaths

RULE = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg-app/providers"


class Token:
    token = "token"
    expires_on = 2**62


class Credential:
    def get_token(self, *scopes: str) -> Token:
        return Token()


class FakeAzure:
    """Resource Graph と、ルールの削除だけを持つ、メモリ上の Azure。"""

    def __init__(self, rows: list[dict[str, str]]) -> None:
        self.rows = rows
        self.queries: list[dict] = []
        self.deleted: list[tuple[str, str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/providers/Microsoft.ResourceGraph/resources":
            body = json.loads(request.content)
            self.queries.append(body)
            # 2 ページに分けて返す。
            if "$skipToken" in body["options"]:
                return httpx.Response(200, json={"data": self.rows[1:]})
            return httpx.Response(200, json={"data": self.rows[:1], "$skipToken": "next"})
        if request.method == "DELETE":
            self.deleted.append((request.url.path, request.url.params["api-version"]))
            return httpx.Response(204)
        return httpx.Response(405)


@pytest.mark.req("FR-MGT-03")
def test_cleanup_deletes_every_amba_rule_under_the_top_group(repo: RepoPaths) -> None:
    """基盤の削除のとき、最上位の管理グループの下の AMBA のルールを、すべて消すこと。"""
    platform = config.load(repo.config)
    rows = [
        {
            "id": f"{RULE}/Microsoft.Insights/metricAlerts/vm-cpu",
            "type": "microsoft.insights/metricalerts",
        },
        {
            "id": f"{RULE}/Microsoft.Insights/scheduledQueryRules/vm-heartbeat",
            "type": "microsoft.insights/scheduledqueryrules",
        },
    ]
    fake = FakeAzure(rows)

    with ArmWriter(Credential(), transport=httpx.MockTransport(fake.handler)) as arm:
        removed = amba.cleanup(arm, platform)

    assert removed == [row["id"] for row in rows]
    assert fake.deleted == [
        (rows[0]["id"], "2026-01-01"),
        (rows[1]["id"], "2026-03-01"),
    ]
    assert fake.queries[0]["managementGroups"] == [platform.root_id]
    assert f"isnotempty(tags['{amba.TAG}'])" in fake.queries[0]["query"]


def test_rules_made_by_amba_are_told_by_the_creator_tag(repo: RepoPaths) -> None:
    """AMBA が作ったものは、作り手のタグで見分ける。監査（Audit-Tag-DeployedBy）と同じタグ。"""
    audit = json.loads(
        (
            repo.lib / "policy_assignments" / "Audit-Tag-DeployedBy.alz_policy_assignment.json"
        ).read_text(encoding="utf-8")
    )
    assert audit["properties"]["parameters"]["creatorTags"]["value"] == [amba.TAG]
    assert amba.made_by_amba({"tags": {amba.TAG: "true"}})
    assert not amba.made_by_amba({"tags": {"deployed_by": "terraform"}})
    assert not amba.made_by_amba({"tags": None})
    assert not amba.made_by_amba({})


def test_cleanup_uses_the_same_types_as_the_management_stack(repo: RepoPaths) -> None:
    """ふだんの片付け（management スタック）と、同じ種類と API バージョンで消すこと。"""
    text = (repo.root / "stacks" / "management" / "amba.tf").read_text(encoding="utf-8")
    found = dict(
        re.findall(r'"(microsoft\.insights/\w+)"\s*=\s*"Microsoft\.Insights/\w+@([\d-]+)"', text)
    )

    assert found == amba.RULE_APIS
    assert f"isnotempty(tags['{amba.TAG}'])" in text
