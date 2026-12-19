"""Entra ID のログが、運用ログのワークスペースに届いているか（FR-MGT-04）。

送る設定は、テナントの管理者が種まき（`uv run alzkit seed apply`）で作る。テナント全体の設定で、
ポータルやパイプラインの ID には作れない。ポータルは、届いた量と最後の時刻を見せるだけ。
基盤を削除してデプロイし直したあとも、届いているかを、ここで確かめられる。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from alzkit import naming
from alzkit.arm import ArmClient
from alzkit.config import ENTRA_ID_LOG_TABLES, Platform
from alzportal.cache import TtlCache

# 届いたかを見る期間。マネージド ID のサインイン（パイプライン、定期通知のジョブ）は、毎日ある。
DAYS = 7

# 先頭の注釈は、見本のデータでの起動が、どの問い合わせかを見分けるのに使う。
QUERY = """// alzportal:entra-logs
union withsource=Source isfuzzy=true {tables}
| summarize Rows = count(), Last = max(TimeGenerated) by Source"""

TITLES = {
    "AuditLogs": "監査ログ（ユーザー、グループ、アプリ、ロールの変更）",
    "SignInLogs": "人のサインイン",
    "NonInteractiveUserSignInLogs": "人のサインインのうち、操作のいらないもの（トークンの更新）",
    "ServicePrincipalSignInLogs": "アプリのサインイン（シークレットか証明書を持つもの）",
    "ManagedIdentitySignInLogs": "マネージド ID のサインイン（パイプライン、ポータルなど）",
    "ProvisioningLogs": "プロビジョニング",
    "MicrosoftGraphActivityLogs": "Microsoft Graph の呼び出し",
    "RiskyUsers": "リスクのあるユーザー",
    "UserRiskEvents": "ユーザーのリスクの検出",
    "RiskyServicePrincipals": "リスクのあるアプリ",
    "ServicePrincipalRiskEvents": "アプリのリスクの検出",
}


@dataclass(frozen=True)
class Arrival:
    """ログの種類ごとの、直近 `DAYS` 日に届いた行の数と、最後に届いた時刻（なければ None）。"""

    category: str
    table: str
    title: str
    rows: int
    last: str | None


class EntraLogs:
    def __init__(
        self,
        platform: Platform,
        arm: ArmClient,
        categories: Sequence[str],
        *,
        remember: float = 600,
    ) -> None:
        self._workspace = naming.platform_resources(platform)["log_analytics_workspace_id"]
        self._arm = arm
        self._tables = {category: ENTRA_ID_LOG_TABLES[category] for category in categories}
        self._cache = TtlCache(remember)

    def arrivals(self) -> list[Arrival]:
        """config/logging.yaml で送ることにした種類ごとの、届き方。"""
        return self._cache.get("arrivals", self._read)

    def _read(self) -> list[Arrival]:
        query = QUERY.format(tables=", ".join(self._tables.values()))
        found = {row["Source"]: row for row in self._arm.logs(self._workspace, query, f"P{DAYS}D")}
        return [
            Arrival(
                category=category,
                table=table,
                title=TITLES[category],
                rows=int(found.get(table, {}).get("Rows", 0)),
                last=found.get(table, {}).get("Last"),
            )
            for category, table in self._tables.items()
        ]

    def forget(self) -> None:
        self._cache.clear()
