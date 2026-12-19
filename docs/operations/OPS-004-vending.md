---
id: OPS-004
title: 払い出しの手順
status: draft
updated: 2026-12-19
---

# 払い出しの手順

利用者にサブスクリプションを払い出す、変える、廃止する、取り消す手順。設計は [DES-006](../design/DES-006-vending.md) にある。

ふだんは、利用者がポータルで申請し、基盤管理者がポータルで承認する。ここに書いた PR は、ポータルが作ってマージする
（下の「申請を承認する」）。ポータルの初期設定が済むまでと、申請にない操作（取り消しなど）は、基盤管理者が PR を出す。

## 申請を承認する

1. ポータルのホームに「あなたの対応を待っている申請が、n 件あります」と出る。「申請」を開く。
2. 申請を開いて、「変わるところ」（いまと、申請の内容）、申請の理由、検査の結果を確かめる。
3. 「承認する」を押す。PR がマージされ、ワークフロー「Vending」が、その払い出しだけに適用する。
   申請の画面が「適用中」から「完了」に変わる。
4. 認められないときは、「差し戻す」を押して、理由を書く。理由は、申請者に見える。PR は閉じられる。

| 起きること | 対処 |
|:--|:--|
| 「検査で失敗」のまま | 検査の一覧から、失敗した検査を GitHub で開いて、原因を確かめる。申請の内容が原因なら、差し戻す。一時的な失敗なら、GitHub で検査をやり直す |
| 「適用で失敗」になった | GitHub の Issue にも届く。失敗した実行を開いて、原因を直す。直した後の `main` へのマージか、毎日の定期実行で、適用される |
| 承認で「PR をマージできませんでした」と出る | 申請の後に、同じファイルが別の PR で変わった。差し戻して、出し直してもらう |
| 既存のサブスクリプションを使う払い出しの申請 | 承認の前に、下の「払い出す（既存のサブスクリプションを使う）」の 1 と 2 を行う |

申請の PR を、GitHub で直接マージしたり閉じたりしない。マージすると、だれが承認したかが、ポータルの記録に残らない。
閉じると、ポータルは、差し戻しとして扱う。

## 前提

| 必要なもの | 確認の方法 |
|:--|:--|
| 基盤がデプロイ済み | [OPS-002](OPS-002-landing-zone-lifecycle.md) の「確かめる」 |
| ワークフロー「Landing zone」の `main` での最後の実行で、`bootstrap` が成功している（払い出し用の ID がある） | GitHub の Actions |

## 払い出す（既存のサブスクリプションを使う）

1. サブスクリプションが、最上位の管理グループ（`<root_id>`）の下にあることを確かめる。
   新しいサブスクリプションは、既定でそこに置かれる。ほかの場所にあるなら、動かす。

   ```bash
   az account management-group subscription add --name <root_id> --subscription <サブスクリプション ID>
   ```

2. 払い出し用の ID に、そのサブスクリプションの所有者を割り当てる。サブスクリプションの所有者が、1 回だけ行う。

   ```bash
   principal=$(az identity show --name id-<root_id>-cicd-vending \
     --resource-group rg-<root_id>-control-<リージョンの短縮名> \
     --subscription <常設部分のサブスクリプション ID> --query principalId -o tsv)
   az role assignment create --assignee-object-id "$principal" --assignee-principal-type ServicePrincipal \
     --role Owner --scope "/subscriptions/<サブスクリプション ID>"
   ```

3. 定義のファイル `config/landing-zones/<名前>.yaml` を足す PR を出す。PR には、定義のファイルだけを入れる
   （ほかの変更と一緒にすると、基盤のパイプラインも動く）。書き方は
   [DES-006](../design/DES-006-vending.md) の 2 章。手元で確かめるなら、次を実行する。

   ```bash
   uv run alzkit validate --strict
   ```

4. ワークフロー「Vending」が、その払い出しだけの plan を作る。ジョブ「<名前> / Plan」の要約で確かめる。
5. マージする。「Vending」が、その払い出しだけを apply し、実環境テストを通す。
   基盤のパイプラインは動かない。ほかの払い出しにも触れない。
   `corp` の VNet は、apply の 1〜2 分後にハブにつながる。テストは、つながるまで待つ。

## 払い出す（サブスクリプションを新しく作る）

**この流れは、実環境で確かめられていない**（検証に使っているアカウントが、サブスクリプション数の上限に達しているため。
[OPS-001](OPS-001-initial-setup.md) の「サブスクリプションの数」）。

最初に 1 回だけ行うこと。

1. `config/platform.yaml` に、請求先を書く（PR にする。ポータルからは変えられない）。

   ```yaml
   billing:
     # Microsoft Customer Agreement: 請求書セクション
     scope: /providers/Microsoft.Billing/billingAccounts/<ID>/billingProfiles/<ID>/invoiceSections/<ID>
     # Enterprise Agreement: 登録アカウント
     # scope: /providers/Microsoft.Billing/billingAccounts/<ID>/enrollmentAccounts/<ID>
   ```

2. 請求の管理者が、払い出し用の ID（`id-<root_id>-cicd-vending`）に、請求先でサブスクリプションを作れるロールを割り当てる。
   - Microsoft Customer Agreement: Azure ポータルの「コストの管理と請求」→ 請求書セクション →「アクセス制御 (IAM)」で、
     「Azure サブスクリプション作成者」を割り当てる。
   - Enterprise Agreement: 登録アカウントで、`SubscriptionCreator` を割り当てる
     （Microsoft の文書「Azure Enterprise Agreement サービス プリンシパル名にロールを割り当てる」）。

その後は、定義のファイルから `subscription_id` を省くと、名前 `<root_id>-<払い出しの名前>` のサブスクリプションが作られる。
手順は、上の 3 から 5 と同じ。

## 変える

定義のファイルを変える PR を出して、マージする。変えられる項目と、変えたときに起きることは、
[DES-006](../design/DES-006-vending.md) の 2 章の表にある。

- VNet の大きさ（`size`）は、変えても反映されない。払い出した後に広げる方法は、まだ用意していない。
- サブネットを足すときは、一覧の最後に足す。
- Defender for Cloud のプランを変えるときは、`defender_plans` に、有効にしたいものをすべて書く
  （書いた内容が、全体の既定の代わりになる）。行を消すと、全体の既定に戻る。
  外したプランは無料の段階に戻り、そのプランの費用は止まる。

## ポリシーの適用除外を足す、延ばす、やめる

基盤のポリシーに拒否されたものを通すときは、定義のファイルの `exemptions` に書く。
書き方は [DES-006](../design/DES-006-vending.md) の 2 章、考え方は [DES-003](../design/DES-003-governance.md) の 3.8、
利用者向けの説明は [GUIDE-002](../guide/GUIDE-002-guardrails.md)。

1. 対象の割り当てと、その中のポリシーを確かめる。拒否のメッセージ（`RequestDisallowedByPolicy`）に、
   割り当ての ID（`policyAssignment.id`）と、ポリシーの参照 ID（`policyDefinitionReferenceId`）が出る。
2. 定義に項目を足す PR を出す。`assignment` は `<管理グループ>/<割り当ての名前>`
   （ID の `<root_id>-landingzones` は `landingzones`、最上位は `root`）。
   範囲は、できるだけ狭くする（リソースグループか、リソース 1 つ）。リソースグループとリソースは、先に作っておく。
3. PR の plan で、作られる適用除外を確かめる。ない割り当てや、割り当てにないポリシーを書いていると、plan が失敗する。
4. 理由と期限（付けたなら）が妥当なら、マージする。ワークフロー「Vending」が、その払い出しにだけ適用する。作った直後から効く。

- 延ばすときは、`expires` を書き換える PR を出す。期限をなくすときは、`expires` を消す。
- やめるときは、項目を消す PR を出す。
- 期限を付けたものは、期限まで 30 日以内になると、毎日の実行が Issue（ラベル `exemptions`）で知らせる。期限を過ぎると効かなくなり、
  次の実行で、適用除外そのものも消える。項目を延ばすか消すと、次の日の実行で Issue が閉じる。
- 手元で確かめるには `uv run alzkit policy exemptions`。

## 廃止する

定義のファイルに `decommissioned: true` を足す PR を出して、マージする。
サブスクリプションは、廃止用の管理グループへ移る。リソースは消えない。新しいリソースは作れなくなる。

戻すときは、その行を消す。

## 取り消す

払い出しのために作ったもの（ロール割り当て、予算、VNet、所属、リンク）を消す。サブスクリプションそのものは消えず、
最上位の管理グループの直下に戻る。

1. 利用者のリソースが VNet に残っていないことを確かめる（残っていると、VNet の削除が失敗する）。
2. 定義のファイルに `removed: true` を足す PR を出す。ファイルは消さない。
3. マージする。ワークフロー「Vending」が、その払い出しのものを消し、残っていないことを確かめる。
4. 払い出し用の ID の所有者の割り当ては残る。サブスクリプションをほかの用途に回すなら、消す。
5. 定義のファイルは、消し終えた後なら、いつ消してもよい。

`removed: true` を書かずにファイルを消すと、VNet がある払い出しでは、plan の検査が失敗する（誤って消すのを防ぐため）。
ファイルを戻して、上の手順でやり直す。

## 確かめる

```bash
uv run pytest --live tests/spec/test_landing_zones.py                      # すべての払い出し
uv run pytest --live tests/spec/test_landing_zones.py --instance <名前>    # 1 件だけ
```

## うまくいかないとき

| 起きること | 原因と対処 |
|:--|:--|
| 配置（`placement`）が `AuthorizationFailed` で失敗し続ける | 払い出し用の ID が、そのサブスクリプションの所有者でない。上の 2 を行って、ジョブをやり直す |
| サブスクリプションの作成が `SubscriptionCountReachedLimit` で失敗する | アカウントのサブスクリプション数の上限。Azure のサポートに引き上げを依頼するか、既存のものを使う |
| plan の検査が「許可のない削除」で失敗する | 取り消しに、削除の許可を書いていない。上の「取り消す」の 2 |
| plan が `Resource not found`（`data.azapi_resource.exempted_assignment`）で失敗する | 適用除外の `assignment` に、ない割り当てを書いている。管理グループと名前を、割り当ての ID と見比べる |
| plan が `Resource precondition failed`（policies に、割り当てにない名前があります）で失敗する | `policies` に、その割り当てにない参照 ID を書いている。メッセージに、書ける名前の一覧が出る |
| 適用除外の作成が `ResourceGroupNotFound` で失敗し続ける | `resource_group` のリソースグループが、まだない。先に作る |
| 実環境テストが「適用除外が定義と一致しない」で失敗する | 定義を通さずに、基盤のポリシーの適用除外が作られている。消すか、定義に書く |
| ネットワークグループへの所属が失敗の状態（`Failed`）になる | VNet をほかの操作が変更している間に入れた。ジョブをやり直す（作り直される） |
| 利用者が VNet を作ろうとすると、`RequestDisallowedByPolicy`（`Deny-VNet-Without-Ipam`）で断られる | 正しい動作。VNet のアドレスは、基盤のプールから取る。定義の `networks` に足して、申請する |
| VNet の削除が `InUseSubnetCannotBeDeleted` などで失敗する | 利用者のリソースが残っている。片付けてから、ジョブをやり直す |
