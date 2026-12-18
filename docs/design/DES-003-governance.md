---
id: DES-003
title: 詳細設計書（管理グループとポリシー）
status: draft
audience: platform
updated: 2026-12-18
---

# 詳細設計書（管理グループとポリシー）

管理グループの階層、基盤用サブスクリプションの配置、ポリシーの設計。全体の方式は
[DES-001](DES-001-architecture.md)、ID と権限は [DES-002](DES-002-control-plane.md) にある。

## 1. 構成

```mermaid
flowchart TB
  ROOT[テナントルート]
  ROOT --> ALZ[alz<br>Azure Landing Zones]
  ROOT --> CAN[alz-canary<br>検証用。同じ構成、サブスクリプションなし]
  ROOT -.階層の外.-> CP[常設部分のサブスクリプション]
  ALZ --> PLAT[alz-platform]
  ALZ --> LZ[alz-landingzones]
  ALZ --> SB[alz-sandbox]
  ALZ --> DEC[alz-decommissioned]
  PLAT --> MGMT[alz-management]
  PLAT --> CONN[alz-connectivity]
  PLAT --> IDEN[alz-identity]
  PLAT --> SEC[alz-security]
  LZ --> CORP[alz-corp]
  LZ --> ONL[alz-online]
  MGMT --- S1[(management)]
  CONN --- S2[(connectivity)]
  IDEN --- S3[(identity)]
  SEC --- S4[(security)]
```

| スタック | 内容 | apply 用の ID |
|:--|:--|:--|
| `management-groups` | 最上位より下の管理グループ（本番、検証用）と、基盤用サブスクリプションの配置 | bootstrap |
| `policy-canary` | 検証用の階層へのポリシーの適用 | governance |
| `policy` | 本番の階層へのポリシーの適用。修復用の ID への、基盤のリソースを対象にしたロール割り当て | governance |

ポリシーのスタックは、ポリシーが参照する基盤のリソースを作るスタック（`management` など）の後にデプロイし、
先に削除する（[ADR-0024](../adr/ADR-0024-policy-after-platform-resources.md)）。

最上位の 2 つ（`alz`、`alz-canary`）は種まきが作り、基盤を削除しても残す。その下が基盤になる。
階層を bootstrap の ID で作る理由は [ADR-0021](../adr/ADR-0021-hierarchy-is-built-by-bootstrap.md) にある。

## 2. 管理グループ

階層は `config/management-groups.yaml` に 1 回だけ書く。本番と検証用は、同じ定義から作る。

| 決まり | 内容 |
|:--|:--|
| ID | `<最上位の ID>-<名前>`。例: `alz-corp`、`alz-canary-corp` |
| 表示名 | 検証用の階層は、末尾に ` (canary)` を付ける |
| 深さ | 最上位から 3 段まで。Terraform は、深さごとにリソースを分けて順に作る |
| 親 | 親を先に書く。`uv run alzkit validate` が確かめる |
| ポリシーのまとまり | `archetypes` に書く。ALZ ライブラリのものと、`lib/archetype_definitions/` のもの |
| サブスクリプション | `subscriptions` に、そこへ置く基盤用サブスクリプションを書く。どれも、ちょうど 1 か所に置く |

- ALZ の現行アーキテクチャのうち、`local`（主権クラウド向けの拡張）は作らない。
- AI ワークロード専用の管理グループは作らない（[ADR-0012](../adr/ADR-0012-ai-workloads.md)）。
- 検証用の階層には、サブスクリプションを置かない。定義と割り当てが Azure に受け付けられることを確かめるために使う。

### サブスクリプションの配置

| 時点 | 基盤用サブスクリプションの場所 |
|:--|:--|
| 種まきの後、基盤をデプロイする前 | `alz` の直下 |
| 基盤のデプロイ後 | `config/management-groups.yaml` に書いた管理グループ |
| 基盤の削除後 | `alz` の直下（配置を外すと、既定の配置先に戻る） |

どの時点でも、階層の外（テナントルートの直下）には出ない。常設部分のサブスクリプションは、
逆に、どの時点でも階層の外に置く。基盤のポリシーと、基盤を作る ID の権限が、常設部分に及ばないようにするため。

### 一時的な失敗への対処

管理グループは、作った直後や消した直後に、ほかの操作から見えないことがある。次の失敗は再試行する。

| 失敗 | 起きる場面 |
|:--|:--|
| 親の管理グループが見つからない | 親を作った直後に子を作る |
| 子が残っている | 子を消した直後に親を消す |
| 権限がない | 作った直後の管理グループに、権限がまだ伝わっていない |
| 所有者の割り当てに失敗 | 消した直後に、同じ名前で作り直す |

## 3. ポリシー

### 3.1 何をどこに割り当てるか

```mermaid
flowchart LR
  Y[config/management-groups.yaml] -->|alzkit lib generate| A[lib/architecture_definitions/]
  L[ALZ ライブラリ<br>版を固定] --> P[alz プロバイダーの<br>データソース]
  A --> P
  C[lib/ の独自の定義] --> P
  S[config/platform.yaml<br>config/policy.yaml] --> M[modules/policy]
  P --> M
  M -->|azapi| AZ[定義、イニシアティブ、<br>割り当て、ロール割り当て]
```

- ALZ ライブラリは `lib/alz_library_metadata.json` で版を固定して参照する。
- どの管理グループにどのまとまり（アーキタイプ）を適用するかは、`lib/architecture_definitions/` に置く。
  `config/management-groups.yaml` から生成するので、手で編集しない。古くなっていれば検証が失敗する。
- `alz` プロバイダーは、ライブラリを読んで計算するためだけに使う（データソース）。
  Azure への適用は `azapi` で行う（[ADR-0002](../adr/ADR-0002-azapi-only.md)）。
- 中身は `modules/policy` にあり、`policy-canary` と `policy` は、対象の階層を渡すだけの薄いスタック。
  同じものが、先に検証用の階層へ適用される。

### 3.2 この基盤だけの割り当て

| アーキタイプ | 管理グループ | 割り当て | 目的 |
|:--|:--|:--|:--|
| `platform_custom` | `platform` | `Audit-Tag-DeployedBy`、`Audit-Tag-DeployedBy-Rg` | 基盤のサブスクリプションで、共通タグ `deployed_by` のないリソースとリソースグループを検出する。Terraform で管理していないものを見つける |
| `root_custom` | 最上位 | `Deploy-Diag-LogsAudit` | リソースの診断ログのうち、監査の種類だけをログの保存先へ送る（3.4） |

タグの定義は ALZ ライブラリのもの（`Audit-Tags-Mandatory`、`Audit-Tags-Mandatory-Rg`）を使う。
利用者のサブスクリプションには割り当てない（利用者のリソースは、この基盤の Terraform の管理の外にある）。
診断ログの定義は、Azure の組み込みのイニシアティブ（監査の種類だけを送るもの）を使う。

### 3.3 基盤の値の渡し方

ALZ の割り当ては、ログの保存先などを仮の値で持っている。`modules/policy/settings.tf` で、この基盤の値を渡す。
参照先のリソースの ID は命名規則から組み立てる。ほかのスタックの state は読まない。

| 値 | 渡す内容 |
|:--|:--|
| ログの保存先 | `law-<root_id>-<リージョン>`（`management` スタックが作る） |
| 監視エージェントの ID、データ収集ルール | `id-<root_id>-ama-<リージョン>`、`dcr-<root_id>-<用途>-<リージョン>` |
| Private DNS ゾーンの置き場所 | 接続用サブスクリプションの `rg-<root_id>-dns-<リージョン>`。ゾーンごとの ID は渡さない（ポリシーが置き場所から組み立てる） |
| DDoS 保護プラン | プランがあるとき（`ddos_protection: network`）だけ渡す。ないときは、VNet を関連付けるポリシーを無効にする |
| Defender for Cloud の通知先、サービス正常性の通知先 | `config/platform.yaml` の `contacts` |

仮の値が残っていないことは、plan の検査と実環境テストの両方で確かめる。

### 3.4 費用のかかる割り当ての出し分け

対象のリソースに対して費用のかかる機能を自動で有効にする割り当ては、切り替え項目が有効なときだけ割り当てる。
対応は `config/policy.yaml` の `gated_assignments` に書く。

| 切り替え項目 | 割り当て | `free` | `production` |
|:--|:--|:--|:--|
| `defender_paid_plans` | `Deploy-MDEndpoints`、`Deploy-MDEndpointsAMA`、`Deploy-MDFC-DefSQL-AMA`、`Deploy-MDFC-OssDb`、`Deploy-MDFC-SqlAtp`、`Deploy-SQL-Threat` | 割り当てない | 割り当てる |
| `ddos_protection`（`network` のとき） | `Enable-DDoS-VNET` | 割り当てない | 割り当てる |
| `vm_insights` | `Deploy-VM-Monitoring`、`Deploy-VMSS-Monitoring`、`Deploy-vmHybr-Monitoring` | 割り当てない | 割り当てる |
| `change_tracking` | `Deploy-VM-ChangeTrack`、`Deploy-VMSS-ChangeTrack`、`Deploy-vmArc-ChangeTrack` | 割り当てない | 割り当てる |
| `vm_backup` | `Deploy-VM-Backup` | 割り当てない | 割り当てる |
| `resource_logs_all` | `Deploy-Diag-LogsCat`（すべての種類の診断ログを送る） | 割り当てない | 割り当てる |
| `resource_logs_all`（無効のとき） | `Deploy-Diag-LogsAudit`（監査の種類だけを送る） | 割り当てる | 割り当てない |

診断ログは取り込んだ量に応じて費用がかかる。`free` は監査の種類だけを集める。

Defender for Cloud の構成（`Deploy-MDFC-Config-H224`）は、どちらのプロファイルでも割り当てる。
有料プランを有効にするパラメーターは、`defender_paid_plans` が有効なときだけ有効にする。
無料の基本機能（セキュアスコア、推奨事項）は、どちらでも使える（[ADR-0016](../adr/ADR-0016-defender-for-cloud.md)）。

### 3.5 修復用の ID とロール

修復（DeployIfNotExists、Modify）をするポリシーの割り当ては、マネージド ID を持つ。
ポリシーが「修復に要る」と宣言しているロールを、その ID に割り当てる。

| ロールの対象 | 割り当てるスタック | 条件 |
|:--|:--|:--|
| 管理グループ | `policy-canary`、`policy` | |
| 特定のリソース（ログの保存先） | `policy` | 対象を作るスタックが、ポリシーより上にある |
| 特定のリソース（Private DNS ゾーン） | `policy` | 同上。接続のスタックを作るまでは、割り当てない（フェーズ 4） |

- 対象が特定のリソースのロールは、本番の階層でだけ割り当てる。検証用の階層にはサブスクリプションがなく、
  修復が動かない。検証用の階層の ID に、本番のリソースへの権限を持たせない。
- どのリソースグループが「先にできている」かは、`modules/policy/settings.tf` の `resource_groups_ready` に書く。
  まだ割り当てていないものは、スタックの出力 `role_assignments_waiting` に出る。

- 割り当てられるロールは `config/policy-roles.yaml` にあるものだけ。governance の ID は、それ以外を割り当てられない。
  ライブラリの更新で新しいロールが要るようになったら、plan の検査が失敗する。必要性を確かめて一覧に足す。
- 割り当て先の種類（`principalType`）を必ず書く。書かないと Azure が拒否する（governance の条件のため）。
- ALZ の独自のロール定義は作らない。governance はロール定義を作れない。要るかどうかはフェーズ 5 で決める。

### 3.6 ガードレールの強制

ALZ のガードレール（`Enforce-GR-*`、`Enforce-Encrypt-CMK0` など）は、ライブラリの既定のまま、
違反を拒否せずに記録だけする設定（DoNotEnforce）で割り当てる。どれを強制に切り替えるかは、
サンプルアプリで影響を確かめてから決める（フェーズ 5 と 7）。

### 3.7 修復

自動修復型のポリシー（DeployIfNotExists、Modify）が自分で直すのは、割り当てた後に作られたか、変更されたリソースだけ。
割り当てより前からあるもの（サブスクリプションそのものを含む）は、修復タスクを作って直す。

`policy` スタックの apply の直後に、同じジョブで `alzkit policy remediate` を実行する。

1. 本番の階層の下にあるサブスクリプションで、ポリシーの評価をやり直す
2. 自動修復型のポリシーに非準拠のリソースを、サブスクリプションと割り当てごとに数える
3. その組ごとに修復タスクを作り、終わるまで待つ。失敗したタスクがあれば、ジョブを失敗にする

- 評価と修復に要るリソースプロバイダー（`Microsoft.PolicyInsights`）は、`policy` スタックが
  基盤用サブスクリプションのすべてに登録する（[ADR-0023](../adr/ADR-0023-resource-providers-declared-per-stack.md)）。
- 手元からも同じコマンドで実行できる（`uv run alzkit policy remediate`）。
- 修復が作るもの（サブスクリプションのアクティビティログを送る設定、Defender for Cloud の設定、
  サービス正常性のアラート）は、Terraform の state に入らない。基盤を削除しても残る
  （[OPS-002](../operations/OPS-002-landing-zone-lifecycle.md)）。

## 4. デプロイと削除

`landing-zone.yaml` が、スタックを `config/stacks.yaml` の順に扱う。

| きっかけ | 動作 |
|:--|:--|
| PR | すべてのスタックの plan と、plan の検査 |
| `main` へのマージ | デプロイ済みのスタックにだけ apply する。基盤をデプロイしていなければ、何も変えない |
| 手動で `deploy` | すべてのスタックを上から順に apply し、スタックごとに実環境テストを通す |
| 手動で `destroy` | すべてのスタックを下から順に削除し、最後に、残っているものがないことを確かめる |

- デプロイと削除は `main` からだけ実行できる。
- 削除は、確認の入力（最上位の管理グループ ID）が合っているときだけ動く。
- 通常の変更（PR とマージ）で、基盤が新しく作られたり、消えたりすることはない。
- ポータルの管理者用の画面は、このワークフローを起動する（フェーズ 6）。

手順は [OPS-002](../operations/OPS-002-landing-zone-lifecycle.md) にある。

## 5. テスト

| 種類 | 確かめること |
|:--|:--|
| 単体（`tests/unit`） | 階層の解決と命名が Terraform と Python で一致する。生成した定義が設定と合っている。割り当ての出し分け。ワークフローのジョブの順序が、スタックの一覧と合っている |
| plan の検査（`tests/plan`） | スタックが、宣言した種類のリソースだけを扱う。ロールが一覧にある。割り当て先の種類を書いている。割り当てに仮の値が残っていない |
| 実環境（`tests/spec/test_management_groups.py`） | 階層が設定とちょうど一致する（過不足なし）。サブスクリプションの配置。検証用の階層にサブスクリプションがない。bootstrap 以外の ID が所有者になっていない |
| 実環境（`tests/spec/test_policy_canary.py`、`test_policy.py`） | 設計が前提にする割り当てがある。費用のかかる割り当てがプロファイルどおり。仮の値がない。基盤のリソースを指している。修復用の ID が、許可したロールだけを持つ。本番の階層が、検証用で確かめたものと同じ。本番の階層の修復用の ID が、ログの保存先を対象にしたロールを持つ。修復の結果（基盤用サブスクリプションのアクティビティログが保存先へ送られている、セキュリティ連絡先が設定されている）。基盤のリソースが、強制しているポリシーに違反していない |
| 実環境（`tests/spec/test_destroyed.py`） | 基盤の削除後に、管理グループ、割り当て、独自の定義が残っていない。サブスクリプションが `alz` の直下に戻っている |

## 6. これから決めること

| 項目 | 時期 |
|:--|:--|
| AMBA（Azure Monitor Baseline Alerts）のポリシー | フェーズ 3 |
| 払い出したサブスクリプションの修復と、定期的な修復 | フェーズ 5、7 |
| Private DNS ゾーンを対象にしたロール割り当て | フェーズ 4 |
| AI サービスで許可するモデルとリージョン | フェーズ 5 |
| 強制に切り替えるガードレール、ALZ の独自のロール定義 | フェーズ 5、7 |
| 適用除外（期限必須、期限前の警告） | フェーズ 5、6 |
