"""費用のかかる部品を外す前の、切り離し。ADR-0047。

部品は、接続のスタック（ハブ）→ ポリシーのスタック → 払い出しのスタックの順に作り、
後のものが前のものを使う。外すときは逆で、使っている側が先に手放さないと、Azure が消すのを断る。
パイプラインは作る順に動くので、外す部品があるときだけ、接続のスタックの前に、ここで手放させる。

- DDoS 保護プラン: 関連付いた VNet があると消せない（Microsoft の文書）。
  関連付けはポリシー（Modify）が付け直すので、先にその効果を止めてから（policy）、
  払い出しの VNet（landing-zones）と、ハブの VNet（connectivity）を外す
- DNS Private Resolver: 転送ルールセットは、VNet のリンクがあると消せない。
  払い出しが作ったリンク（AI ワークロード用の VNet）を消す（landing-zones）
- ファイアウォール: ポリシーの下の、払い出しごとのルールのまとまり（rcg-lz-*）を消す
  （landing-zones）

それぞれ、そのリソースを作った ID で実行する。
何を手放すかは、切り替え項目と Azure の実際の状態で決まる。
外す部品がないときは何もしない（何度実行しても同じ）。手放したものは、後で動く各スタックの
Terraform が、なくなったものとして state から外す。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from alzkit import naming
from alzkit.arm import ArmClient, ArmError, ArmWriter
from alzkit.config import Platform

# Terraform と同じ API バージョン（tests/unit/test_detach.py が確かめる）。
NETWORK_API = "2026-03-01"
FORWARDING_API = "2022-07-01"
ASSIGNMENT_API = "2026-07-01"
ROLE_ASSIGNMENT_API = "2022-04-01"

# VNet を DDoS 保護プランに関連付ける割り当て
# （modules/policy/settings.tf の ddos_join_assignment_names）。
ENABLE_DDOS = "enable-ddos-vnet"
NETWORK_GUARDRAIL = "enforce-gr-network0"
# 払い出しごとのルールのまとまりの名前の頭（stacks/landing-zones/firewall.tf）。
LANDING_ZONE_RULES = "rcg-lz-"

# ポリシーの変更が Azure に行き渡るまで、関連付けを外しても付け直される。間隔をあけてやり直す。
RETRY_INTERVAL = 60.0
RETRY_TIMEOUT = 1800.0
BUSY_CODES = {"AnotherOperationInProgress", "RetryableError", "Conflict"}


@dataclass(frozen=True)
class Step:
    """手放す 1 つの操作。`run` を呼ぶと実行する。"""

    description: str
    run: Callable[[], None]


def plan_id(platform: Platform) -> str:
    return naming.platform_resources(platform)["ddos_protection_plan_id"]


def ddos_removed(platform: Platform, *, destroy: bool = False) -> bool:
    """DDoS 保護プランを外す（切り替え項目が network でない）か、基盤ごと消すか。"""
    return destroy or platform.toggles["ddos_protection"] != "network"


# --- ポリシー（governance の ID）-----------------------------------------------------


def policy_steps(arm: ArmClient, platform: Platform) -> list[Step]:
    """VNet をプランに関連付ける効果を止める。ポリシーのスタックが後で書く値と同じにする。

    - Enable-DDoS-VNET: 割り当てを強制しない（ポリシーのスタックが、後で割り当てごと消す）
    - Enforce-GR-Network0: DDoS の 1 本を Disabled にし、プランの ID を空にする
    - プランを範囲にしたロールの割り当て（修復用の ID がプランに参加する権限）を消す
    """
    if not ddos_removed(platform):
        return []
    ddos_plan = plan_id(platform)
    if arm.get_or_none(ddos_plan, NETWORK_API) is None:
        return []

    steps: list[Step] = []
    for assignment_id in _ddos_assignments(arm, platform):
        found = arm.get(assignment_id, ASSIGNMENT_API)
        body = _released_assignment(found)
        if body is not None:
            steps.append(
                Step(
                    f"プランに関連付ける効果を止める: {assignment_id}",
                    _put(arm, assignment_id, ASSIGNMENT_API, body),
                )
            )
    for role_assignment in arm.list(
        f"{ddos_plan}/providers/Microsoft.Authorization/roleAssignments",
        ROLE_ASSIGNMENT_API,
        **{"$filter": "atScope()"},
    ):
        if not role_assignment["id"].lower().startswith(ddos_plan.lower() + "/"):
            continue
        steps.append(
            Step(
                f"プランへの参加の権限を消す: {role_assignment['id']}",
                _delete(arm, role_assignment["id"], ROLE_ASSIGNMENT_API),
            )
        )
    return steps


def _ddos_assignments(arm: ArmClient, platform: Platform) -> list[str]:
    query = " ".join(
        [
            "policyresources",
            "| where type =~ 'microsoft.authorization/policyassignments'",
            f"| where name in~ ('{ENABLE_DDOS}', '{NETWORK_GUARDRAIL}')",
            "| project id",
            "| order by id asc",
        ]
    )
    return [row["id"] for row in arm.graph(query, management_groups=[platform.root_id])]


def _released_assignment(found: dict[str, Any]) -> dict[str, Any] | None:
    """効果を止めた割り当ての本体。もう止まっていれば None。"""
    properties = dict(found["properties"])
    name = found["name"].lower()
    if name == ENABLE_DDOS:
        if properties.get("enforcementMode") == "DoNotEnforce":
            return None
        properties["enforcementMode"] = "DoNotEnforce"
    else:
        parameters = dict(properties.get("parameters") or {})
        released = {"vnetModifyDdos": {"value": "Disabled"}, "ddosPlanResourceId": {"value": ""}}
        if all(parameters.get(key) == value for key, value in released.items()):
            return None
        properties["parameters"] = {**parameters, **released}
    body: dict[str, Any] = {"properties": properties}
    for key in ("identity", "location"):
        if key in found:
            body[key] = found[key]
    return body


# --- 払い出し（vending の ID）-----------------------------------------------------


def landing_zone_steps(
    arm: ArmClient,
    platform: Platform,
    *,
    sleep: Callable[[float], None] = time.sleep,
    timeout: float = RETRY_TIMEOUT,
) -> list[Step]:
    """払い出しが作った、ハブの部品を使うものを手放す。"""
    resources = naming.platform_resources(platform)
    connectivity = f"/subscriptions/{platform.subscriptions['connectivity']}/".lower()
    steps: list[Step] = []

    for region in resources["network_regions"].values():
        if not platform.toggles["firewall"]:
            policy = region["firewall_policy_id"]
            if arm.get_or_none(policy, NETWORK_API) is not None:
                for group in arm.list(f"{policy}/ruleCollectionGroups", NETWORK_API):
                    if group["name"].startswith(LANDING_ZONE_RULES):
                        steps.append(
                            Step(
                                f"払い出しのファイアウォールのルールを消す: {group['id']}",
                                _delete(arm, group["id"], NETWORK_API),
                            )
                        )
        if not platform.toggles["dns_private_resolver"]:
            ruleset = region["forwarding_ruleset_id"]
            if arm.get_or_none(ruleset, FORWARDING_API) is not None:
                hub = region["hub_virtual_network_id"].lower()
                for link in arm.list(f"{ruleset}/virtualNetworkLinks", FORWARDING_API):
                    network = link["properties"]["virtualNetwork"]["id"].lower()
                    if network != hub:
                        steps.append(
                            Step(
                                f"転送ルールセットへのリンクを消す: {link['id']}",
                                _delete(arm, link["id"], FORWARDING_API),
                            )
                        )

    if ddos_removed(platform):
        for network_id in associated_networks(arm, platform):
            if not network_id.lower().startswith(connectivity):
                steps.append(_detach_network(arm, network_id, sleep=sleep, timeout=timeout))
    return steps


def associated_networks(arm: ArmClient, platform: Platform) -> list[str]:
    """DDoS 保護プランに関連付いた VNet（読める範囲）。"""
    plan = plan_id(platform).lower()
    query = " ".join(
        [
            "resources",
            "| where type =~ 'microsoft.network/virtualnetworks'",
            f"| where tolower(tostring(properties.ddosProtectionPlan.id)) == '{plan}'",
            "| project id",
            "| order by id asc",
        ]
    )
    return [row["id"] for row in arm.graph(query, management_groups=[platform.root_id])]


# --- ハブ（connectivity の ID）-----------------------------------------------------


def connectivity_steps(
    arm: ArmClient,
    platform: Platform,
    *,
    destroy: bool = False,
    sleep: Callable[[float], None] = time.sleep,
    timeout: float = RETRY_TIMEOUT,
) -> tuple[list[Step], list[str]]:
    """ハブの VNet を、DDoS 保護プランから外す。

    返すのは、手放す操作と、ほかにまだ関連付いている VNet（あれば、プランの削除が断られる）。
    """
    if not ddos_removed(platform, destroy=destroy):
        return [], []
    plan = arm.get_or_none(plan_id(platform), NETWORK_API)
    if plan is None:
        return [], []
    connectivity = f"/subscriptions/{platform.subscriptions['connectivity']}/".lower()
    networks = [item["id"] for item in plan["properties"].get("virtualNetworks") or []]
    steps = [
        _detach_network(arm, network_id, sleep=sleep, timeout=timeout)
        for network_id in networks
        if network_id.lower().startswith(connectivity)
    ]
    others = [
        network_id for network_id in networks if not network_id.lower().startswith(connectivity)
    ]
    return steps, others


# --- 共通 ---------------------------------------------------------------------


def _detach_network(
    arm: ArmClient,
    network_id: str,
    *,
    sleep: Callable[[float], None],
    timeout: float,
) -> Step:
    def run() -> None:
        writer = _writer(arm)
        waited = 0.0
        while True:
            found = writer.get(network_id, NETWORK_API)
            if not _protected(found):
                return
            properties = {
                key: value
                for key, value in found["properties"].items()
                if key != "ddosProtectionPlan"
            }
            properties["enableDdosProtection"] = False
            body: dict[str, Any] = {"location": found["location"], "properties": properties}
            if found.get("tags"):
                body["tags"] = found["tags"]
            try:
                if not _protected(writer.put(network_id, NETWORK_API, body)):
                    return
            except ArmError as error:
                if error.code not in BUSY_CODES:
                    raise
            # ポリシーの効果を止めた直後は、まだ付け直される。
            if waited >= timeout:
                raise TimeoutError(f"DDoS 保護プランから外せませんでした: {network_id}")
            sleep(RETRY_INTERVAL)
            waited += RETRY_INTERVAL

    return Step(f"VNet を DDoS 保護プランから外す: {network_id}", run)


def _protected(network: dict[str, Any]) -> bool:
    properties = network.get("properties") or {}
    return bool(properties.get("ddosProtectionPlan") or properties.get("enableDdosProtection"))


def _put(arm: ArmClient, path: str, api_version: str, body: dict[str, Any]) -> Callable[[], None]:
    def run() -> None:
        _writer(arm).put(path, api_version, body)

    return run


def _delete(arm: ArmClient, path: str, api_version: str) -> Callable[[], None]:
    def run() -> None:
        _writer(arm).delete(path, api_version)

    return run


def _writer(arm: ArmClient) -> ArmWriter:
    if not isinstance(arm, ArmWriter):
        raise TypeError("変更には ArmWriter が要ります（--dry-run では実行しない）")
    return arm
