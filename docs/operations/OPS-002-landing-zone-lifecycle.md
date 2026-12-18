---
id: OPS-002
title: 基盤のデプロイと削除の手順
status: draft
updated: 2026-12-18
---

# 基盤のデプロイと削除の手順

基盤（管理グループ、ログ基盤、ネットワーク、ポリシー）をまとめてデプロイ・削除する手順。常設部分（state、CI 用の ID、
最上位の管理グループ）は対象外で、削除しても残る。設計は [DES-003](../design/DES-003-governance.md) の 4 章にある。

## 前提

| 必要なもの | 確認の方法 |
|:--|:--|
| 種まきと `bootstrap` スタックが済んでいる | [OPS-001](OPS-001-initial-setup.md) の「確かめる」 |
| ワークフロー「Landing zone」の `main` での最後の実行で、`bootstrap` が成功している | GitHub の Actions |
| リポジトリのワークフローを手動で実行できる権限 | |

## デプロイする

1. GitHub の Actions →「Landing zone」→ Run workflow を開く。
2. ブランチは `main`、`action` は `deploy` を選んで実行する。
3. スタックが上から順に適用される。常設部分（`bootstrap`）、検証用の階層（管理グループ → ポリシー）、続けて本番
   （管理グループ → ログ基盤 → ネットワーク → ポリシー → 払い出し）。スタックごとに、plan、plan の検査、
   apply、実環境テストが動く。どれかが失敗すると、後ろのスタックは動かない。GitHub の環境に承認者を設定している場合は、apply の前に承認で止まる。

コマンドで起動する場合。

```bash
gh workflow run landing-zone.yaml --ref main -f action=deploy
```

途中で失敗したら、原因を直して、もう一度 `deploy` を実行する。できているものはそのまま残り、続きから進む。

## 変更を反映する

設定やコードの変更は、PR を出して `main` にマージする。

- PR では、すべてのスタックの plan と検査が動く。差分はジョブの要約に出る。
- 払い出しの定義（`config/landing-zones/`）だけの変更では、このワークフローは動かない。
  払い出しのワークフロー「Vending」が、その 1 件だけ適用する（[OPS-004](OPS-004-vending.md)）。
- マージすると、**基盤がデプロイ済みのときだけ** apply される。新しく足したスタックも、このときデプロイされる。
  基盤をデプロイしていない間は、何も変わらない。
- apply は、デプロイと同じ順に進む。検証用の階層への適用か、その実環境テストが失敗すると、本番は変わらない。
  Issue（`landing-zone-failure`）が開くので、原因を直す PR を出す。

## 削除する

1. 払い出しの PR を、削除が終わるまでマージしない。動いている「Vending」の実行があれば、終わるのを待つ。
2. GitHub の Actions →「Landing zone」→ Run workflow を開く。
3. ブランチは `main`、`action` は `destroy`、`confirm` に最上位の管理グループ ID
   （`config/platform.yaml` の `root_id`）を入力して実行する。
4. スタックが下から順に削除される（払い出し → ポリシー → ネットワーク → ログ基盤 → 管理グループ、
   その後に検証用の階層のポリシー → 管理グループ）。最後に、残っているものがないことと、
   常設部分が無事なことを確かめる。

```bash
gh workflow run landing-zone.yaml --ref main -f action=destroy -f confirm=<root_id>
```

削除で消えるものと、残るもの。

| 消える | 残る |
|:--|:--|
| 最上位より下の管理グループ（本番、検証用） | 最上位の管理グループ（`alz`、`alz-canary`）と、管理グループの設定 |
| ポリシーの割り当て、独自の定義、修復用の ID へのロール割り当て | state 用ストレージ、CI 用の ID とその権限 |
| 基盤用サブスクリプションの配置（`alz` の直下に戻る） | サブスクリプションそのもの |
| ログの保存先のリソースグループ（ワークスペース、データ収集ルール、通知先、アラート） | ワークスペースのログ。削除から 14 日間は、同じ名前で作り直すと戻る |
| 基盤用サブスクリプションの予算、管理グループの診断設定 | 費用の実績、リソースプロバイダーの登録 |
| | ポリシーの修復が基盤用サブスクリプションに作ったもの（下の表） |

ポリシーの修復が作ったものは、Terraform の state にないので、削除しても残る。どれも無料で、
次のデプロイでそのまま使われる（送り先のワークスペースは、同じ名前で戻る）。

| 残るもの | 場所 | 消したいとき |
|:--|:--|:--|
| アクティビティログを送る診断設定（`subscriptionToLa`） | サブスクリプション | ポータルの「アクティビティ ログ」→「アクティビティ ログのエクスポート」 |
| Defender for Cloud のセキュリティ連絡先と、ワークスペースへの書き出しの設定 | サブスクリプション、`rg-<root_id>-defender-export` | Defender for Cloud の「環境設定」、リソースグループの削除 |
| サービス正常性のアラートと通知先 | `rg-<root_id>-service-health` | リソースグループの削除 |

`confirm` が合っていない、または `main` 以外から実行した場合は、最初のジョブで止まり、何も削除しない。

## Entra ID の監査ログを送る（1 回だけ）

Entra ID の監査ログ（ユーザーやグループ、アプリの変更の記録）を、ログの保存先へ送る。
テナント全体の管理者（グローバル管理者かセキュリティ管理者）の権限が要るので、パイプラインではなく、
基盤管理者が、最初のデプロイの後に 1 回だけ実行する。基盤を削除しても設定は残り、次のデプロイでまた送られる。

```bash
workspace=$(az resource show --ids "/subscriptions/<管理用サブスクリプション ID>/resourceGroups/rg-<root_id>-logs-<リージョンの短縮名>/providers/Microsoft.OperationalInsights/workspaces/law-<root_id>-<リージョンの短縮名>" --query id -o tsv)
az rest --method put \
  --url "https://management.azure.com/providers/microsoft.aadiam/diagnosticSettings/to-law?api-version=2017-04-01" \
  --body "{\"properties\": {\"workspaceId\": \"$workspace\", \"logs\": [{\"category\": \"AuditLogs\", \"enabled\": true}]}}"
```

サインインのログ（`SignInLogs` など）は、Entra ID P1 以上のライセンスがあるときだけ送れる。量が多いので、
送る前に費用を見積もる。

## 確かめる

デプロイ後。

```bash
uv run pytest --live tests/spec/test_management_groups_canary.py tests/spec/test_policy_canary.py \
  tests/spec/test_management_groups.py tests/spec/test_management.py \
  tests/spec/test_connectivity.py tests/spec/test_policy.py
```

削除後。

```bash
uv run pytest --live --after-destroy tests/spec/test_destroyed.py tests/spec/test_bootstrap.py
```

## 差分だけを見る

`action` に `plan` を選ぶと、何も変えずに、設定と実環境の差分を表示する。どのブランチからでも実行できる。
