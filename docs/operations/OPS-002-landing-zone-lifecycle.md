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
| ポータルの基盤管理者であること。ポータルの初期設定（GitHub App）が済んでいる | ポータルの「管理」に「初期設定は済んでいます」と出る（[OPS-001](OPS-001-initial-setup.md) の手順 6） |

ポータルを使わずに GitHub から起動する場合は、ポータルの代わりに、リポジトリのワークフローを手動で実行できる権限が要る。

## デプロイする

1. ポータルの「管理」を開く。
2. 「基盤をデプロイする」を押し、出てきた説明を確かめて「デプロイを始める」を押す。
3. スタックが上から順に適用される。常設部分（`bootstrap`）、検証用の階層（管理グループ → ポリシー）、続けて本番
   （管理グループ → ログ基盤 → ネットワーク → ポリシー → 払い出し）。スタックごとに、plan、plan の検査、
   apply、実環境テストが動く。どれかが失敗すると、後ろのスタックは動かない。GitHub の環境に承認者を設定している場合は、apply の前に承認で止まる。
4. 進み具合は、同じ画面に出る。画面を閉じても、デプロイは進む。開き直せば、続きが見える。
   全部が「成功」になり、状態が「デプロイ済み」になれば終わり。30 分ほどかかる。

途中で失敗したら、失敗したスタックの「ログ」で原因を確かめ、直してから、もう一度デプロイする。
できているものはそのまま残り、続きから進む。

動いている間は、次のデプロイや削除を始められない。だれが、いつ起動したかは、「管理」の履歴に出る。

GitHub から起動する場合（ポータルが使えないとき）。Actions →「Landing zone」→ Run workflow で、ブランチは `main`、
`action` は `deploy` を選ぶ。コマンドでは、次のとおり。動くものは、ポータルから起動したときと同じ。

```bash
gh workflow run landing-zone.yaml --ref main -f action=deploy
```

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

1. 払い出しの PR を、削除が終わるまでマージしない。
2. ポータルの「管理」を開き、「基盤を削除する」を押す。
3. 出てきた説明を確かめ、最上位の管理グループ ID（`config/platform.yaml` の `root_id`）を入力して、
   「削除を始める」を押す。払い出しの適用（「Vending」の実行）が動いている間は、始められない。終わってから、もう一度押す。
4. スタックが下から順に削除される（払い出し → ポリシー → ネットワーク → ログ基盤 → 管理グループ、
   その後に検証用の階層のポリシー → 管理グループ）。最後に、残っているものがないことと、
   常設部分が無事なことを確かめる。
5. 進み具合は、同じ画面に出る。全部が「成功」になり、状態が「未デプロイ」になれば終わり。

GitHub から起動する場合（ポータルが使えないとき）。先に、動いている「Vending」の実行がないことを確かめる。
Actions →「Landing zone」→ Run workflow で、ブランチは `main`、`action` は `destroy`、`confirm` に最上位の管理グループ ID を入力する。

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
| Defender for Cloud の有料のプラン（無料の段階に戻る）と、通知先の設定 | Defender for Cloud の無料の基本機能 |
| アクティビティログを送る設定、サービス正常性の通知（`rg-<root_id>-service-health-<リージョン>`） | |

基盤用サブスクリプションに、基盤が置いたものは残らない。残っていないことは、削除のあとの実環境テスト
（`tests/spec/test_destroyed.py`）が確かめる。
アクティビティログを送る設定は、置いたあとも、消したあとも、Azure が 30 分ほど古い内容を返すことがある。
そのあいだは、テストが待つ（最大 35 分）。削除してすぐにデプロイし直しても、失敗しない
（[ADR-0029](../adr/ADR-0029-subscription-settings-by-terraform.md)）。

確認の入力が合っていない場合は、ポータルが起動を断る。GitHub から起動して `confirm` が合っていない、
または `main` 以外から実行した場合は、最初のジョブで止まり、何も削除しない。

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

GitHub の Actions →「Landing zone」→ Run workflow で、`action` に `plan` を選ぶと、何も変えずに、
設定と実環境の差分を表示する。どのブランチからでも実行できる。
