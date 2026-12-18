---
id: OPS-001
title: 初期構築の手順（種まき）
status: draft
updated: 2026-12-18
---

# 初期構築の手順（種まき）

パイプラインが自分で動けるようになるまでの最小限を、人の権限で作る手順。
新しいテナントで最初に 1 回行う。作るものと設計は [DES-002](../design/DES-002-control-plane.md) にある。

## 前提

| 必要なもの | 確認の方法 |
|:--|:--|
| テナントルート（`/`）の所有者、またはユーザー アクセス管理者と共同作成者 | Azure ポータルの「管理グループ」→ テナントルート →「アクセス制御」 |
| Entra ID で、アプリ登録を作り、テナント全体の同意を与えられるロール（グローバル管理者、または特権ロール管理者） | Entra ID の「ロールと管理者」 |
| 設定に書いたサブスクリプション（基盤用と常設部分）が有効 | `uv run pytest tests/spec/test_tenant.py --live` |
| `uv`、Azure CLI | `uv --version`、`az version` |
| `config/platform.yaml` に実際の値が入っている | `uv run alzkit validate --strict` |

グローバル管理者は、Entra ID の「プロパティ」→「Azure リソースのアクセス管理」を有効にすると、
テナントルートのユーザー アクセス管理者になれる。種まきが終わったら無効に戻してよい。

### サブスクリプションの数

最小は 4 つ（常設部分用、管理用、接続用、セキュリティ用）。ID 用（ドメインコントローラーなど、ID の基盤を置く）は、
置くものがなければ省略できる。省略するときは、`config/platform.yaml` の `subscriptions` と `budgets`、
`config/management-groups.yaml` の `subscriptions: [identity]` を書かない。

課金アカウントには、持てるサブスクリプションの数の上限がある（契約の種類によって違う。この基盤を検証した
Microsoft Customer Agreement の環境では、5 つで上限に達した）。上限に達していると、払い出しでサブスクリプションを新しく作れない
（`SubscriptionCountReachedLimit`）。その場合は、既存のサブスクリプションを使う払い出しにするか、
Azure サポートに上限の引き上げを依頼する。

## 手順

### 1. サインインする

```bash
az login --tenant <テナント ID>
```

### 2. 何が作られるかを確かめる

```bash
uv run alzkit seed plan
```

読み取りだけを行い、作成・変更・削除するものを一覧で表示する。
基盤用サブスクリプションが管理グループ階層の外にあれば、最上位の管理グループ（`root_id`）の直下へ移す。
すでに階層の中にあるものは動かさない。

「毎回実行」と表示されるもの（最上位の管理グループへの、リソースプロバイダーの登録）は、
登録の状態を読む方法がないので、実行のたびに頼む。何度頼んでも、結果は同じ。

ポータルのためのもの（置き場所と、サインイン用のアプリ登録）も、ここで作る。アプリ登録には、
サインインに要るアクセス許可（`openid`、`profile`、`email`）への、テナント全体の同意を与える
（[DES-007](../design/DES-007-portal.md) の 12 章）。実行した人が、ポータルの最初の基盤管理者になる。

### 3. 実行する

```bash
uv run alzkit seed apply
```

数分かかる。途中で失敗したら、原因を直してもう一度実行する。できているものはそのまま残る。

### 4. 結果をコミットする

`config/seed.yaml` ができる。plan 用の ID のクライアント ID、ポータルのアプリ登録の ID、ポータルのホスト名が
入っている。どれも秘密ではない。PR を出して `main` にマージする。

### 5. パイプラインを動かす

`main` へのマージで、ワークフロー「Landing zone」が動く。最初のジョブで、`bootstrap` スタックが、
残りのスタックの state の置き場所と ID を作る。基盤のスタックは、デプロイするまで plan だけで、何も作らない。最初の実行で、GitHub の環境
（`plan`、`bootstrap`）が自動で作られる。

同じマージで、ワークフロー「Portal」も動く。ポータルの ID と権限ができた後に、ポータルをデプロイし、
デプロイしたポータルを、ブラウザーを自動で操作して確かめる。ポータルの URL は、`config/seed.yaml` の
`portal_hostname`（`uv run alzkit ci portal-url` でも表示できる）。

ここまでで常設部分ができる。基盤（管理グループ、ポリシーなど）のデプロイは
[OPS-002](OPS-002-landing-zone-lifecycle.md) で行う。

### 6. GitHub の環境を保護する（推奨）

リポジトリの Settings → Environments で、apply 用の環境（`plan` 以外）に次を設定する。

| 設定 | 値 | 効果 |
|:--|:--|:--|
| Required reviewers | 基盤管理者 | apply の前に承認で止まる |
| Deployment branches and tags | Selected branches: `main` | `main` 以外のブランチから ID を使えない |

設定しなくてもパイプラインは動く。その場合、リポジトリに書き込める人は、
承認なしで apply でき、ブランチからも ID を使える。

## 確かめる

```bash
uv run alzkit seed plan                                   # 変更が必要なもの: 0 件
uv run pytest --live tests/spec/test_tenant.py tests/spec/test_bootstrap.py
```

## やり直す、設定を変える

種まきは何度実行してもよい。手で変えられた設定は、あるべき値に戻る。
次のときは、もう一度実行する。

- `config/platform.yaml` のサブスクリプションやリポジトリを変えた。
- 種まきが作るものが変わった（`src/alzkit/seed.py` の変更）。`seed plan` が差分を出す。
  新しいものを作ってから、要らなくなったものを消す。`main` にマージする前に実行する
  （マージ後のパイプラインが、新しい権限を前提に動くため）。

### 基盤用サブスクリプションを外すとき

`config/platform.yaml` の `subscriptions` から外す前に、そのサブスクリプションの予算（`budget-<root_id>-<名前>`）を
手で消す。外した後は、パイプラインの ID がそのサブスクリプションへの権限を失うので、予算を消せずに apply が失敗する
（実環境で起きた）。

```bash
az rest --method delete \
  --url "https://management.azure.com/subscriptions/<サブスクリプション ID>/providers/Microsoft.Consumption/budgets/budget-<root_id>-<名前>?api-version=2024-08-01"
```

先に外してしまったときも、同じコマンドで消してから、失敗したジョブをやり直す。

## 取り除く

常設部分ごとやめるときだけ行う。基盤（管理グループ、ポリシーなど）を先に削除しておく
（[OPS-002](OPS-002-landing-zone-lifecycle.md)）。

1. ストレージを削除から守っているポリシーの割り当てを削除する。state 用は `deny-state-storage-delete`
   （リソースグループ `rg-<root_id>-control-<リージョン>` の「ポリシー」）、ポータル用は
   `deny-portal-storage-delete`（リソースグループ `rg-<root_id>-portal-<リージョン>` の「ポリシー」）。
2. リソースグループ `rg-<root_id>-portal-<リージョン>` と `rg-<root_id>-control-<リージョン>` を削除する。
   ID と、ID へのロール割り当ても消える
   （管理グループとサブスクリプションに残った割り当ては「不明な ID」と表示されるので、削除する）。
   Entra ID の「アプリの登録」で、ポータルのアプリ登録（`<表示名> ポータル`）を削除する。
3. 基盤用サブスクリプションを `<root_id>` の外へ移してから、管理グループ `<root_id>`、`<root_id>-canary` を削除する。
4. 管理グループの設定を既定に戻す（テナントルートの管理グループ →「設定」）。
