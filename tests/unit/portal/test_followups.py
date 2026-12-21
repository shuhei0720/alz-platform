"""部品を切り替えたあとに、パイプラインでは片付かないもの（お知らせの項目）。"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import httpx
import pytest

from alzkit import naming
from alzkit.arm import ArmClient
from alzkit.config import Platform
from alzportal import demo
from alzportal.followups import BACKUP_KEY, SENTINEL_KEY, Followups

pytestmark = pytest.mark.req("FR-PRT-17")

SALES = "aaaaaaaa-0000-4000-8000-000000000001"
CATEGORIES = ["AuditLogs", "ManagedIdentitySignInLogs"]


def _with(platform: Platform, **toggles: Any) -> Platform:
    return replace(platform, toggles={**platform.toggles, **toggles})


class FakeAzure:
    """Resource Graph、Sentinel のワークスペース、ログの検索に答える。"""

    def __init__(self, platform: Platform, *, vaults: int, workspace: bool, rows: int) -> None:
        self.workspace = naming.platform_resources(platform)["sentinel_workspace_id"]
        self.vaults, self.has_workspace, self.rows = vaults, workspace, rows
        self.seen: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        path = request.url.path
        if path == "/providers/Microsoft.ResourceGraph/resources":
            data = [{"subscriptionId": SALES, "total": self.vaults}] if self.vaults else []
            return httpx.Response(200, json={"data": data})
        if path == self.workspace and request.method == "GET":
            if self.has_workspace:
                return httpx.Response(200, json={"id": self.workspace})
            return httpx.Response(404, json={"error": {"code": "ResourceNotFound"}})
        if path == f"{self.workspace}/query":
            columns = [{"name": "Source"}, {"name": "Rows"}, {"name": "Last"}]
            rows = [["AuditLogs", self.rows, "2026-12-20T00:00:00Z"]] if self.rows else []
            return httpx.Response(200, json={"tables": [{"columns": columns, "rows": rows}]})
        return httpx.Response(404, json={"error": {"code": "NotInTest"}})


def _found(platform: Platform, azure: FakeAzure) -> dict[str, list[dict[str, Any]]]:
    transport = httpx.MockTransport(azure.handle)
    with ArmClient(demo.DemoCredential(), transport=transport) as arm:
        return Followups(platform, arm, CATEGORIES).found()


def test_backups_made_by_the_policy_are_noticed_after_turning_vm_backup_off(
    platform: Platform,
) -> None:
    off = _with(platform, vm_backup=False, sentinel=False)
    azure = FakeAzure(off, vaults=2, workspace=False, rows=0)

    found = _found(off, azure)

    assert [(item["kind"], item["key"], item["total"]) for item in found[SALES]] == [
        ("followup", BACKUP_KEY, 2)
    ]
    assert set(found[SALES][0]["titles"]) == {"ja", "en"}
    # 探すのは、ポリシーが作った名前のコンテナーだけ。基盤の階層の下を探す。
    body = json.loads(azure.seen[0].content)
    assert "name startswith 'RSVault-'" in body["query"]
    assert body["managementGroups"] == [naming.management_group_ids(off)["root"]]


def test_backups_are_expected_while_vm_backup_is_on(platform: Platform) -> None:
    on = _with(platform, vm_backup=True, sentinel=False)
    azure = FakeAzure(on, vaults=2, workspace=False, rows=0)

    assert _found(on, azure) == {}
    assert azure.seen == []


def test_sentinel_without_entra_id_logs_asks_for_the_seed(platform: Platform) -> None:
    on = _with(platform, vm_backup=True, sentinel=True)
    azure = FakeAzure(on, vaults=0, workspace=True, rows=0)

    found = _found(on, azure)

    security = on.subscriptions["security"]
    assert [(item["kind"], item["key"]) for item in found[security]] == [("followup", SENTINEL_KEY)]
    query = json.loads(azure.seen[-1].content)
    assert query["timespan"] == "P7D"
    assert "AuditLogs, AADManagedIdentitySignInLogs" in query["query"]


def test_sentinel_with_entra_id_logs_needs_nothing(platform: Platform) -> None:
    on = _with(platform, vm_backup=True, sentinel=True)

    assert _found(on, FakeAzure(on, vaults=0, workspace=True, rows=5)) == {}


def test_sentinel_before_its_workspace_is_deployed_needs_nothing_yet(platform: Platform) -> None:
    on = _with(platform, vm_backup=True, sentinel=True)
    azure = FakeAzure(on, vaults=0, workspace=False, rows=0)

    assert _found(on, azure) == {}
    # ワークスペースがなければ、ログは探さない。
    assert all(not request.url.path.endswith("/query") for request in azure.seen)
