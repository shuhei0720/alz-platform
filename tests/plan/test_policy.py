"""ポリシーの割り当ての検査。"""

from __future__ import annotations

import pytest

from alzkit import naming, plan

AMBA_RULE_TYPES = frozenset(
    {
        "microsoft.insights/metricalerts",
        "microsoft.insights/scheduledqueryrules",
        "microsoft.insights/activitylogalerts",
    }
)


@pytest.mark.req("FR-GOV-02")
def test_policy_assignments_carry_no_placeholder_values(changes: list[plan.Change]) -> None:
    """ポリシーの割り当てに、ALZ ライブラリの仮の値（placeholder など）が残っていないこと。"""
    found = plan.placeholder_values(changes)

    assert not found, (
        "ライブラリの仮の値が残っています。modules/policy/settings.tf で、この基盤の値を渡すか、"
        "使われないパラメーターとして落としてください:\n"
        + "\n".join(f"  {item.address} {item.path} = {item.value}" for item in found[:20])
    )


def _amba_rules(value: object) -> list[dict]:
    """ポリシーの定義のデプロイのテンプレートにある、AMBA のアラートのルール。"""
    if isinstance(value, list):
        return [rule for item in value for rule in _amba_rules(item)]
    if not isinstance(value, dict):
        return []
    found = [rule for item in value.values() for rule in _amba_rules(item)]
    if str(value.get("type", "")).lower() in AMBA_RULE_TYPES and "_deployed_by_amba" in (
        value.get("tags") or {}
    ):
        found.append(value)
    return found


def _is_service_health(rule: dict) -> bool:
    """サービス正常性のルール。AMBA のものは割り当てない（Terraform が置く。ADR-0029）。"""
    conditions = rule.get("properties", {}).get("condition", {}).get("allOf", [])
    return {"field": "category", "equals": "ServiceHealth"} in conditions


@pytest.mark.req("FR-MGT-03")
def test_amba_alerts_carry_a_description_the_notification_recognises(
    changes: list[plan.Change],
) -> None:
    """AMBA のポリシーが作るアラートのルールの説明が、通知（アラート処理ルール）の条件に合うこと。

    合わないルールのアラートは、だれにも届かない。ライブラリの更新で、説明の決まりから外れた
    ルールが増えたら、ここで分かる（modules/config の amba_alert_descriptions に足す）。
    """
    missing = sorted(
        f"{change.address}: {rule.get('properties', {}).get('description')!r}"
        for change in changes
        if change.arm_type == "Microsoft.Authorization/policyDefinitions" and change.after
        for rule in _amba_rules(change.after.get("body"))
        if not _is_service_health(rule)
        and not any(
            marker in str(rule.get("properties", {}).get("description", ""))
            for marker in naming.AMBA_ALERT_DESCRIPTIONS
        )
    )

    assert not missing, "通知の条件に合わない AMBA のルールがあります:\n" + "\n".join(missing)
