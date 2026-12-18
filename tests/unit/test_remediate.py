from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from alzkit import config, remediate
from alzkit.arm import ArmWriter
from alzkit.paths import RepoPaths

SUBSCRIPTION = "11111111-1111-1111-1111-111111111111"
ASSIGNMENT = (
    "/providers/microsoft.management/managementgroups/alz"
    "/providers/microsoft.authorization/policyassignments/"
)


class Token:
    token = "token"
    expires_on = 2**62


class Credential:
    def get_token(self, *scopes: str) -> Token:
        return Token()


class FakePolicyInsights:
    """ポリシーの評価、準拠状況の検索、修復タスクだけを持つ、メモリ上の Azure。"""

    def __init__(self, non_compliant: list[dict[str, Any]], final_state: str = "Succeeded") -> None:
        self.non_compliant = non_compliant
        self.final_state = final_state
        self.evaluated: list[str] = []
        self.tasks: dict[str, dict[str, Any]] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/descendants"):
            items = [
                {"name": "alz-platform", "type": "Microsoft.Management/managementGroups"},
                {"name": SUBSCRIPTION, "type": "/subscriptions"},
            ]
            return httpx.Response(200, json={"value": items})
        if path.endswith("/triggerEvaluation"):
            self.evaluated.append(path.split("/")[2])
            return httpx.Response(200)
        if path.endswith("/queryResults"):
            assert "deployifnotexists" in request.url.params["$filter"]
            return httpx.Response(200, json={"value": self.non_compliant})
        if "/remediations/" in path and request.method == "PUT":
            self.tasks[path] = json.loads(request.content)
            return httpx.Response(201, json={"properties": {"provisioningState": "Accepted"}})
        if "/remediations/" in path and request.method == "GET":
            return httpx.Response(200, json={"properties": {"provisioningState": self.final_state}})
        return httpx.Response(405)


@pytest.fixture
def platform(repo: RepoPaths) -> config.Platform:
    return config.load(repo.config, repo.schemas)


def _run(fake: FakePolicyInsights, platform: config.Platform, **options: bool) -> list:
    with ArmWriter(
        Credential(), transport=httpx.MockTransport(fake.handler), sleep=lambda _: None
    ) as arm:
        return remediate.run(arm, platform, **options)


@pytest.mark.req("FR-GOV-07")
def test_non_compliant_resources_get_a_remediation_task_per_policy(
    platform: config.Platform,
) -> None:
    fake = FakePolicyInsights(
        [
            {
                "policyAssignmentId": f"{ASSIGNMENT}deploy-azactivity-log",
                "policyDefinitionReferenceId": "",
                "resources": 1,
            },
            {
                "policyAssignmentId": f"{ASSIGNMENT}deploy-mdfc-config-h224",
                "policyDefinitionReferenceId": "securityEmailContact",
                "resources": 1,
            },
        ]
    )

    results = _run(fake, platform)

    # 評価は、階層の下にあるサブスクリプションでだけやり直す（管理グループは数えない）。
    assert fake.evaluated == [SUBSCRIPTION]
    assert all(result.succeeded for result in results)
    assert all(path.startswith(f"/subscriptions/{SUBSCRIPTION}/") for path in fake.tasks)
    bodies = sorted(
        (task["properties"] for task in fake.tasks.values()),
        key=lambda item: item["policyAssignmentId"],
    )
    assert bodies == [
        {
            "policyAssignmentId": f"{ASSIGNMENT}deploy-azactivity-log",
            "resourceDiscoveryMode": "ExistingNonCompliant",
        },
        {
            "policyAssignmentId": f"{ASSIGNMENT}deploy-mdfc-config-h224",
            "policyDefinitionReferenceId": "securityEmailContact",
            "resourceDiscoveryMode": "ExistingNonCompliant",
        },
    ]


@pytest.mark.req("FR-GOV-07")
def test_nothing_is_created_when_everything_is_compliant(platform: config.Platform) -> None:
    fake = FakePolicyInsights([])

    assert _run(fake, platform) == []
    assert fake.tasks == {}


@pytest.mark.req("FR-GOV-07")
def test_a_failed_task_is_reported(platform: config.Platform) -> None:
    fake = FakePolicyInsights(
        [
            {
                "policyAssignmentId": f"{ASSIGNMENT}a",
                "policyDefinitionReferenceId": "",
                "resources": 2,
            }
        ],
        final_state="Failed",
    )

    results = _run(fake, platform, skip_evaluation=True)

    assert fake.evaluated == []
    assert [(result.state, result.succeeded) for result in results] == [("Failed", False)]
