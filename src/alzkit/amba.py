"""AMBA（Azure Monitor Baseline Alerts）のポリシーが作ったアラートのルールの片付け。ADR-0044。

AMBA のルールのうち、リソースごとのメトリックのルールなどは、対象のリソースのリソースグループに
置かれる。割り当てを外しても、スタックを消しても残り、費用がかかり続ける。

- 切り替え項目 amba を無効にしたとき: management スタックの Terraform が消す
  （stacks/management/amba.tf）
- 基盤を削除するとき: パイプラインが、management スタックを消す前に、ここで消す
  （uv run alzkit amba cleanup。management スタックの ID で実行する）
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from alzkit.arm import ArmClient, ArmWriter
from alzkit.config import Platform

# AMBA のポリシーが、作るルールに付けるタグ。
TAG = "_deployed_by_amba"
# ルールの種類（小文字）と、消すときの API バージョン。stacks/management/amba.tf と同じ。
RULE_APIS = {
    "microsoft.insights/metricalerts": "2026-01-01",
    "microsoft.insights/scheduledqueryrules": "2026-03-01",
    "microsoft.insights/activitylogalerts": "2026-01-01",
}
QUERY = " ".join(
    [
        "resources",
        f"| where type in~ ({', '.join(repr(name) for name in RULE_APIS)})",
        f"| where isnotempty(tags['{TAG}'])",
        "| project id, type = tolower(type)",
        "| order by id asc",
    ]
)


def made_by_amba(resource: Mapping[str, Any]) -> bool:
    """AMBA のポリシーが作ったもの（作り手のタグがある）か。

    リソースごとのルールは、対象のリソースのリソースグループに置かれる。Terraform の管理外のものを
    見つける監査（Audit-Tag-DeployedBy）と、実環境テストは、これを除いて数える。
    """
    return TAG in (resource.get("tags") or {})


def rules(arm: ArmClient, platform: Platform) -> list[tuple[str, str]]:
    """最上位の管理グループの下にある、AMBA のルールの ID と種類。"""
    rows = arm.graph(QUERY, management_groups=[platform.root_id])
    return [(row["id"], row["type"]) for row in rows]


def cleanup(arm: ArmWriter, platform: Platform) -> list[str]:
    """AMBA のルールを、すべて消す。消したルールの ID を返す。"""
    found = rules(arm, platform)
    for rule_id, rule_type in found:
        arm.delete(rule_id, RULE_APIS[rule_type])
    return [rule_id for rule_id, _ in found]
