"""部品を切り替えたあとに、パイプラインでは片付かないものを、お知らせの項目にする（FR-PRT-17）。

- VM の自動バックアップ（切り替え項目 vm_backup）を無効にしても、ポリシーが作った Recovery Services
  コンテナーと、その中のバックアップは残る。消すとバックアップのデータは戻らないので、基盤は消さない。
  残っている間、そのサブスクリプションのお知らせに出す（宛先は、払い出しの所有者。基盤管理者は、
  ポータルで全部を見る）。
- Microsoft Sentinel（sentinel）を有効にしても、Entra ID のログを Sentinel のワークスペースへ送る
  設定は、テナントの管理者が種まき（`uv run alzkit seed apply`）で置く。テナント全体の設定で、
  パイプラインの ID には置けない。Sentinel のワークスペースに Entra ID のログが届いていなければ、
  セキュリティ用サブスクリプションのお知らせに出す（宛先は、セキュリティの連絡先）。

Sentinel を無効にしたときの、Entra ID の送る設定の削除も、種まきが行う。送り先のワークスペースは
デプロイで消えるので、残った設定は何も送らず、費用もかからない。テナント全体の設定はポータルの ID
には読めないので、これはお知らせに出さない（切り替え項目の説明と、OPS-001 に書く）。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Sequence
from typing import Any

from alzkit import naming
from alzkit.arm import ArmClient
from alzkit.config import ENTRA_ID_LOG_TABLES, Platform
from alzportal import entra_logs, i18n
from alzportal.i18n import t

WORKSPACE_API = "2026-03-01"

# 組み込みのポリシー「タグのない仮想マシンに、新しい Recovery Services コンテナーで
# バックアップを設定する」（98d0b9f8-fd90-49c9-88e2-d3baf3b0dd86。ALZ の Deploy-VM-Backup）が
# 作るコンテナーは、名前が RSVault-<リージョン>-<リソースグループの GUID> になる（ポリシーの
# テンプレートの変数 vaultName）。
POLICY_VAULT_PREFIX = "RSVault-"

BACKUP_QUERY = f"""// alzportal:backup-vaults
resources
| where type =~ 'microsoft.recoveryservices/vaults' and name startswith '{POLICY_VAULT_PREFIX}'
| summarize total = count() by subscriptionId"""

BACKUP_KEY = "followup:backup-vaults"
SENTINEL_KEY = "followup:sentinel-entra-logs"


class Followups:
    def __init__(self, platform: Platform, arm: ArmClient, categories: Sequence[str]) -> None:
        self._platform = platform
        self._arm = arm
        self._tables = [ENTRA_ID_LOG_TABLES[category] for category in categories]
        self._root = naming.management_group_ids(platform)["root"]

    def found(self) -> dict[str, list[dict[str, Any]]]:
        """サブスクリプションごとの項目。`kind` は followup、`total` は残っているものの数。"""
        found: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for subscription_id, item in [*self._backups(), *self._sentinel()]:
            found[subscription_id].append(item)
        return dict(found)

    def _backups(self) -> list[tuple[str, dict[str, Any]]]:
        if self._platform.toggles.get("vm_backup"):
            return []
        rows = self._arm.graph(BACKUP_QUERY, management_groups=[self._root])
        titles = _titles(
            lambda: t(
                "VM の自動バックアップを止めたあとも、ポリシーが作ったバックアップが残っています",
                "Backups made by the policy remain after automatic VM backup was turned off",
            )
        )
        return [
            (row["subscriptionId"], _item(BACKUP_KEY, titles, int(row["total"])))
            for row in rows
            if row["total"]
        ]

    def _sentinel(self) -> list[tuple[str, dict[str, Any]]]:
        if not self._platform.toggles.get("sentinel"):
            return []
        workspace = naming.platform_resources(self._platform)["sentinel_workspace_id"]
        # ワークスペースは、デプロイで作る。できるまでは、種まきも送る設定を置けない。
        if self._arm.get_or_none(workspace, WORKSPACE_API) is None:
            return []
        query = entra_logs.QUERY.format(tables=", ".join(self._tables))
        rows = self._arm.logs(workspace, query, f"P{entra_logs.DAYS}D")
        if any(int(row.get("Rows") or 0) for row in rows):
            return []
        titles = _titles(
            lambda: t(
                "Entra ID のログが、Sentinel のワークスペースに届いていません",
                "Entra ID logs are not reaching the Sentinel workspace",
            )
        )
        security = self._platform.subscriptions["security"]
        return [(security, _item(SENTINEL_KEY, titles, 0))]


def _titles(text: Callable[[], str]) -> dict[str, str]:
    """言語ごとの名前。お知らせの画面は、`titles` から読む人の言語で出す。"""
    found = {}
    for language in i18n.LANGUAGES:
        with i18n.using(language):
            found[language] = text()
    return found


def _item(key: str, titles: dict[str, str], total: int) -> dict[str, Any]:
    # 定期通知とメールは、基盤の言語（日本語）で動く。
    title = titles[i18n.DEFAULT]
    return {"kind": "followup", "key": key, "title": title, "titles": titles, "total": total}
