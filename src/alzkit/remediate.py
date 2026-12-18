"""ポリシーの修復。

自動修復型のポリシー（DeployIfNotExists、Modify）は、割り当てた後に作られたリソースしか直さない。
割り当てより前からあるもの（サブスクリプションそのものを含む）は、修復タスクを作って直す。

1. 基盤の階層の下にあるサブスクリプションで、ポリシーの評価をやり直す
2. 自動修復型のポリシーに非準拠のリソースを、サブスクリプションと割り当てごとに数える
3. その組ごとに修復タスクを作り、終わるまで待つ

数えるのは、1 の評価が書いた記録だけ。割り当てを外したり、効果を無効に変えたりしても、
前の記録は 1 日ほど残る。その記録に修復タスクを作ると、失敗する。
"""

from __future__ import annotations

import hashlib
from collections import Counter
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
COLUMNS = "policyAssignmentId, policyDefinitionReferenceId, timestamp"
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


def targets(
    arm: ArmWriter, subscription_ids: list[str], since: datetime | None = None
) -> list[Target]:
    """自動修復型のポリシーに非準拠のリソースがある組。`since` より前の記録は数えない。"""
    # 時刻は ISO 8601 の UTC なので、文字列のまま比べられる。
    oldest = since.strftime("%Y-%m-%dT%H:%M:%S") if since else ""
    found = []
    for subscription_id in subscription_ids:
        rows = arm.query(
            f"/subscriptions/{subscription_id}/{INSIGHTS}/policyStates/latest/queryResults",
            STATES_API,
            **{"$filter": NON_COMPLIANT, "$select": COLUMNS},
        )
        counts = Counter(
            (row["policyAssignmentId"], row.get("policyDefinitionReferenceId") or "")
            for row in rows
            if row["timestamp"] >= oldest
        )
        found += [
            Target(subscription_id, assignment_id, reference_id, resources)
            for (assignment_id, reference_id), resources in sorted(counts.items())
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
    since = None
    if not skip_evaluation:
        since = datetime.now(UTC)
        evaluate(arm, subscription_ids)
    return remediate(arm, platform, targets(arm, subscription_ids, since))
