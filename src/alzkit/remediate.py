"""ポリシーの修復。

自動修復型のポリシー（DeployIfNotExists、Modify）は、割り当てた後に作られたリソースしか直さない。
割り当てより前からあるもの（サブスクリプションそのものを含む）は、修復タスクを作って直す。

1. 基盤の階層の下にあるサブスクリプションで、ポリシーの評価をやり直す
2. 自動修復型のポリシーに非準拠のリソースを、サブスクリプションと割り当てごとに数える
3. その組ごとに修復タスクを作り、終わるまで待つ
"""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime

from alzkit import naming
from alzkit.arm import ArmWriter
from alzkit.config import Platform

GROUP_API = "2023-04-01"
STATES_API = "2019-10-01"
REMEDIATION_API = "2021-10-01"
GROUP_TYPE = "microsoft.management/managementgroups"
INSIGHTS = "providers/Microsoft.PolicyInsights"
NON_COMPLIANT = (
    "complianceState eq 'NonCompliant' and "
    "(policyDefinitionAction eq 'deployifnotexists' or policyDefinitionAction eq 'modify')"
)
BY_ASSIGNMENT = (
    "groupby((policyAssignmentId, policyDefinitionReferenceId), aggregate($count as resources))"
)
SUCCEEDED = "succeeded"
FINISHED = {SUCCEEDED, "failed", "canceled"}


@dataclass(frozen=True)
class Target:
    """修復タスク 1 つの対象。"""

    subscription_id: str
    assignment_id: str
    reference_id: str
    """イニシアティブの中のポリシー。単独のポリシーの割り当てなら空。"""
    resources: int

    @property
    def label(self) -> str:
        name = self.assignment_id.rsplit("/", 1)[-1]
        return f"{self.subscription_id} {name} {self.reference_id}".rstrip()


@dataclass(frozen=True)
class Result:
    target: Target
    state: str

    @property
    def succeeded(self) -> bool:
        return self.state.lower() == SUCCEEDED


def subscriptions(arm: ArmWriter, platform: Platform) -> list[str]:
    """基盤の階層（本番）の下にあるサブスクリプション。"""
    top = naming.management_group_resource_id(naming.management_group_ids(platform)["root"])
    return sorted(
        item["name"]
        for item in arm.list(f"{top}/descendants", GROUP_API)
        if item["type"].lower() != GROUP_TYPE
    )


def evaluate(arm: ArmWriter, subscription_ids: list[str]) -> None:
    """ポリシーの評価をやり直し、終わるまで待つ。数分かかるので、まとめて頼んでから待つ。"""

    def run(subscription_id: str) -> None:
        arm.post(
            f"/subscriptions/{subscription_id}/{INSIGHTS}/policyStates/latest/triggerEvaluation",
            STATES_API,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(run, subscription_ids))


def targets(arm: ArmWriter, subscription_ids: list[str]) -> list[Target]:
    """自動修復型のポリシーに非準拠のリソースがある組。"""
    found = []
    for subscription_id in subscription_ids:
        page = arm.post(
            f"/subscriptions/{subscription_id}/{INSIGHTS}/policyStates/latest/queryResults",
            STATES_API,
            **{"$filter": NON_COMPLIANT, "$apply": BY_ASSIGNMENT},
        )
        if page.get("@odata.nextLink"):
            raise RuntimeError(f"{subscription_id}: 非準拠の組が多すぎて、1 回で読めません")
        found += [
            Target(
                subscription_id=subscription_id,
                assignment_id=row["policyAssignmentId"],
                reference_id=row.get("policyDefinitionReferenceId") or "",
                resources=row["resources"],
            )
            for row in page.get("value", [])
        ]
    return found


def remediate(arm: ArmWriter, platform: Platform, found: list[Target]) -> list[Result]:
    """修復タスクを作り、すべて終わるまで待つ。"""
    # 修復タスクは作り直せないので、実行のたびに名前を変える。
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    started = []
    for target in found:
        key = f"{target.assignment_id}|{target.reference_id}".lower()
        digest = hashlib.sha256(key.encode()).hexdigest()[:12]
        path = (
            f"/subscriptions/{target.subscription_id}/{INSIGHTS}/remediations/"
            f"{platform.root_id}-{digest}-{stamp}"
        )
        properties = {
            "policyAssignmentId": target.assignment_id,
            "resourceDiscoveryMode": "ExistingNonCompliant",
        }
        if target.reference_id:
            properties["policyDefinitionReferenceId"] = target.reference_id
        arm.put(path, REMEDIATION_API, {"properties": properties})
        started.append((target, path))

    def state(task: dict) -> str:
        return str(task["properties"].get("provisioningState", ""))

    return [
        Result(
            target,
            state(
                arm.wait_for(path, REMEDIATION_API, lambda task: state(task).lower() in FINISHED)
            ),
        )
        for target, path in started
    ]


def run(arm: ArmWriter, platform: Platform, *, skip_evaluation: bool = False) -> list[Result]:
    subscription_ids = subscriptions(arm, platform)
    if not skip_evaluation:
        evaluate(arm, subscription_ids)
    return remediate(arm, platform, targets(arm, subscription_ids))
