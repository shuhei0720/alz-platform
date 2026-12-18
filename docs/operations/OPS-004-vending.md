---
id: OPS-004
title: 払い出しの手順
status: draft
updated: 2026-12-18
---

# 払い出しの手順

利用者にサブスクリプションを払い出す、変える、廃止する、取り消す手順。設計は [DES-006](../design/DES-006-vending.md) にある。

ポータルができた後は、利用者の申請と管理者の承認で、ここに書いた PR が自動で作られる（フェーズ 6）。
それまでは、基盤管理者が PR を出す。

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

1. `config/platform.yaml` に、請求先を書く。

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
| ネットワークグループへの所属が失敗の状態（`Failed`）になる | VNet をほかの操作が変更している間に入れた。ジョブをやり直す（作り直される） |
| 利用者が VNet を作ろうとすると、`RequestDisallowedByPolicy`（`Deny-VNet-Without-Ipam`）で断られる | 正しい動作。VNet のアドレスは、基盤のプールから取る。定義の `networks` に足して、申請する |
| VNet の削除が `InUseSubnetCannotBeDeleted` などで失敗する | 利用者のリソースが残っている。片付けてから、ジョブをやり直す |
