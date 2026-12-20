"""エージェントの定義（指示文、ツール、モデル）。Foundry のプロジェクトに、版として置く。

定義の中身からハッシュを計算し、版の札にする（foundry.py）。中身が変わると、新しい版になる。
ツールは読み取りのものだけ（FR-AGT-02）。Azure を読む範囲は、プロジェクトの ID のロールで決まる
（docs/adr/ADR-0036-agents-on-foundry-projects.md）。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from alzkit.seed import ARM_MCP_CONNECTION, ARM_MCP_URL

CONSULT = "consult"
INQUIRY = "inquiry"
INVESTIGATE = "investigate"
KINDS = (CONSULT, INQUIRY, INVESTIGATE)
TITLES = {CONSULT: "構成の相談", INQUIRY: "問い合わせ", INVESTIGATE: "調査"}

INSTRUCTIONS = Path(__file__).parent / "instructions"

# ARM MCP サーバーのツールのうち、読み取りだけのもの。作成、変更、削除、操作の実行は、ここにない。
ARM_TOOLS = (
    "get_resource_type_schema",
    "get_resource",
    "query_costs",
    "execute_query",
    "generate_query",
    "validate_query",
    "list_resource_and_action_types",
    "get_deployment_status",
    "get_async_operation_status",
    "whatif_deployment",
    "get_resource_action_schema",
    "query_aks_costs",
    "get_pricesheet_status",
)
# サブスクリプションを選ばない相談で使うもの。資源を読まない（ID にロールもない）。
# 資源の種類の定義だけを読む。価格は、ポータルの関数（retail_prices）で読む
# （MCP の価格のツールは、評価で、モデルがほとんど選ばなかった）。
GENERAL_ARM_TOOLS = (
    "get_resource_type_schema",
    "list_resource_and_action_types",
    "get_resource_action_schema",
)
LEARN_TOOLS = ("microsoft_docs_search", "microsoft_docs_fetch")
LEARN_URL = "https://learn.microsoft.com/api/mcp"

# ポータルの画面に出ている情報を読む関数（tools.py が、質問した人の権限で実行する）。
# どのエージェントにも入れる（FR-AGT-14）。
PORTAL = (
    "platform_overview",
    "search_docs",
    "read_doc",
    "my_requests",
    "request_detail",
    "my_subscriptions",
    "subscription_posture",
    "subscription_costs",
    "landing_zone_definition",
    "ledger",
    "notices",
    "ip_addresses",
    "cost_allocation",
    "retail_prices",
)
ANSWERING = frozenset({"submit_proposal"})
"""調べるのではなく、答えを出す関数。1 回の回答の、ツールの呼び出しの上限に数えない。"""
# エージェントごとの、ポータルの関数。推奨の構成は、利用者向けの 2 つが出せる（FR-AGT-09）。
NEW_CONSULT = (
    "platform_overview",
    "search_docs",
    "read_doc",
    "retail_prices",
    "submit_proposal",
)
"""サブスクリプションを選んでいない相談（新しく作るもの）の関数。

ほかの関数（申請、台帳、お知らせなど）があると、要らないのに呼んで、上限を使い切る（評価で確かめた）。
"""
FUNCTIONS = {
    CONSULT: (*PORTAL, "submit_proposal"),
    INQUIRY: (*PORTAL, "submit_proposal"),
    INVESTIGATE: (
        *PORTAL,
        "platform_settings",
        "platform_security",
        "query_logs",
        "pipeline_runs",
        "platform_events",
    ),
}


@dataclass(frozen=True)
class Definition:
    kind: str
    name: str
    """Foundry の中の、エージェントの名前。"""
    body: dict[str, Any]
    digest: str


def definition(
    kind: str,
    model: str,
    functions: Mapping[str, dict[str, Any]],
    *,
    subscription: bool,
) -> Definition:
    """エージェントの定義。`functions` は、ポータルの関数の名前から、その定義への対応。

    `subscription` は、利用者がサブスクリプションを選んだか（払い出しのプロジェクトで動く）。
    選んだときだけ、Azure の資源を読む。ポータルの関数は、選ばなくても使える（質問した人が画面で
    見られるものを返す）。調査は、いつも基盤管理者のプロジェクトで動く。
    """
    names = NEW_CONSULT if kind == CONSULT and not subscription else FUNCTIONS[kind]
    reads = kind == INVESTIGATE or subscription
    tools = [
        _arm(ARM_TOOLS if reads else GENERAL_ARM_TOOLS),
        {
            "type": "mcp",
            "server_label": "learn",
            "server_url": LEARN_URL,
            "require_approval": "never",
            "allowed_tools": list(LEARN_TOOLS),
        },
        *(functions[name] for name in names),
    ]
    body = {
        "kind": "prompt",
        "model": model,
        "instructions": instructions(kind, reads=reads),
        "tools": tools,
    }
    digest = hashlib.sha256(
        json.dumps(body, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    return Definition(kind, kind, body, digest)


def instructions(kind: str, *, reads: bool) -> str:
    """指示文。エージェントごとの文に、推奨の構成の出し方、ポータルの情報、共通の決まりを足す。"""
    scope = "reads" if reads else "general"
    proposes = ["proposal.md"] if "submit_proposal" in FUNCTIONS[kind] else []
    parts = [f"{kind}.md", *proposes, "portal.md", f"azure-{scope}.md", "common.md"]
    return "\n\n".join((INSTRUCTIONS / part).read_text(encoding="utf-8").strip() for part in parts)


def _arm(allowed: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "mcp",
        "server_label": "azure",
        "server_url": ARM_MCP_URL,
        # プロジェクトのマネージド ID で認証する。鍵は持たない。
        "project_connection_id": ARM_MCP_CONNECTION,
        "require_approval": "never",
        "allowed_tools": list(allowed),
    }
