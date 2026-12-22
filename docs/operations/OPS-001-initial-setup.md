---
id: OPS-001
title: 初期構築の手順（種まき）
status: approved
updated: 2026-12-22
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
| `config/platform.yaml` と `config/settings.yaml` に実際の値が入っている（下の「設定を書く」） | `uv run alzkit validate --strict` |

グローバル管理者は、Entra ID の「プロパティ」→「Azure リソースのアクセス管理」を有効にすると、
テナントルートのユーザー アクセス管理者になれる。種まきが終わったら無効に戻してよい。

### 設定を書く

基盤全体の入力は、2 つのファイルに書く。

| ファイル | 書くこと | 後から変えるには |
|:--|:--|:--|
| `config/platform.yaml` | 最上位の管理グループ、テナント、基盤用と常設部分用のサブスクリプション、リポジトリ、請求先 | PR で変えて、種まきをやり直す |
| `config/settings.yaml` | リージョンとアドレス空間、アドレスの予約、予算、通知先、定期通知、共通タグ、基盤の構成（プロファイルと切り替え項目） | ポータルの「管理」→「基盤の設定」「基盤の構成」（申請になる）。PR でも変えられる |

このリポジトリをフォークして、自分の環境で使うときは、2 つのファイルを自分の値に書き換え、元の環境のものを消す。

- `config/seed.yaml`（元の環境の種まきの結果。種まきが作り直す）
- `config/landing-zones/` の中の払い出しの定義（元の環境のサブスクリプション）
- `config/teams/` の中のチームの定義（元の環境の人と、元のリポジトリを信頼するアプリの登録）

見本のアプリ（`samples/`）を動かすなら、`samples/sales-portal/app.yaml` のアプリケーション ID を、
自分の環境で作り直したアプリのものに書き換える（[samples/README.md](../../samples/README.md)）。

次のリンクは、元のリポジトリと、元の環境のポータルを指している。動作には関わらないが、公開するなら書き換える。

- `README.md` と `README.ja.md`（CI のバッジ、紹介ページのリンク）
- `SECURITY.md`、`SECURITY.ja.md`、`.github/ISSUE_TEMPLATE/config.yml`（脆弱性の報告先）
- `portal/src/pages/Intro.tsx` の `REPOSITORY`（紹介ページから、リポジトリへのリンク。`tests/unit/test_intro.py` にも同じ値がある）

主リージョン（`role: primary`）と、その短縮名は、種まきの前に決める。常設部分（ポータル、state の置き場所）の場所と
名前に入るので、種まきの後は変えられない（検証が、`config/seed.yaml` の記録と違う設定を通さない）。

### サブスクリプションの数

最小は 4 つ（常設部分用、管理用、接続用、セキュリティ用）。ID 用（ドメインコントローラーなど、ID の基盤を置く）は、
置くものがなければ省略できる。省略するときは、`config/platform.yaml` の `subscriptions`、`config/settings.yaml` の `budgets`、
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
基盤用サブスクリプションに、Defender for Cloud が自動で置いた MCSB の割り当て（`SecurityCenterBuiltIn`）が
残っていれば、消す（[ADR-0016](../adr/ADR-0016-defender-for-cloud.md)）。

「毎回実行」と表示されるもの（最上位の管理グループへの、リソースプロバイダーの登録）は、
登録の状態を読む方法がないので、実行のたびに頼む。何度頼んでも、結果は同じ。

ポータルのためのもの（置き場所、サインイン用のアプリ登録、GitHub App の鍵を置くキーコンテナー）も、ここで作る。アプリ登録には、
サインインに要るアクセス許可（`openid`、`profile`、`email`）への、テナント全体の同意を与える
（[DES-007](../design/DES-007-portal.md) の 12 章）。実行した人が、ポータルの最初の基盤管理者になる。

### 3. 実行する

```bash
uv run alzkit seed apply
```

数分かかる。途中で失敗したら、原因を直してもう一度実行する。できているものはそのまま残る。

### 4. 結果をコミットする

`config/seed.yaml` ができる。plan 用の ID のクライアント ID、ポータルのアプリ登録の ID、ポータルのホスト名、
常設部分を置いたリージョン（主リージョン）が入っている。どれも秘密ではない。PR を出して `main` にマージする。

### 5. パイプラインを動かす

`main` へのマージで、ワークフロー「Landing zone」が動く。最初のジョブで、`bootstrap` スタックが、
残りのスタックの state の置き場所と ID を作る。基盤のスタックは、デプロイするまで plan だけで、何も作らない。最初の実行で、GitHub の環境
（`plan`、`bootstrap`）が自動で作られる。

同じマージで、ワークフロー「Portal」も動く。ポータルの ID と権限ができた後に、ポータルをデプロイし、
デプロイしたポータルを、ブラウザーを自動で操作して確かめる。ポータルの URL は、`config/seed.yaml` の
`portal_hostname`（`uv run alzkit ci portal-url` でも表示できる）。

### 6. ポータルで、GitHub との連携を設定する

ポータルは、GitHub App として、申請を PR にし、基盤のデプロイと削除を起動する。App は、基盤管理者が
ポータルの画面から 1 回だけ作る（[DES-007](../design/DES-007-portal.md) の 7.1）。

1. ポータルを開く。種まきを実行した人が、最初の基盤管理者。リポジトリの持ち主として、GitHub にもサインインしておく
   （組織のリポジトリなら、組織の所有者。先に `config/platform.yaml` の `github.owner_type` を `Organization` にする）。
2. メニューの「管理」→「GitHub で App を作る」。GitHub の画面で、名前を確かめて「Create GitHub App」を押す。
   ポータルに戻り、「GitHub App を作りました」と出る。
3. 「GitHub でインストールする」。GitHub の画面で「Only select repositories」を選び、このリポジトリだけを選んで
   「Install」を押す。ポータルに戻り、「初期設定は済んでいます」と出る。

4. `main` を保護する。「管理」の初期設定の 3 つ目の手順に、同じ案内が出る。
   1. リポジトリの `.github/rulesets/main.json` を、手元に保存する。
   2. GitHub の、リポジトリの Settings → Rules → Rulesets で「New ruleset」→「Import a ruleset」を選び、
      保存したファイルを選んで「Create」を押す。
   3. ポータルに戻り、「確かめ直す」を押す。「初期設定は済んでいます」と出る。

   GitHub CLI を使うなら、リポジトリの管理者として、次のコマンドでも同じ。

   ```bash
   gh api -X POST repos/<所有者>/<リポジトリ>/rulesets --input .github/rulesets/main.json
   ```

App の秘密鍵は、ポータルがキーコンテナーに取り込む。画面にも、ファイルにも出ない。人が保管するものはない。

`main` の保護で、`main` に入れるには、PR と、検査 `Static checks` の合格が要るようになる。
ポータルが関わった変更を、払い出しの定義だけに限る検査は、これがあって、はじめて効く
（[DES-007](../design/DES-007-portal.md) の 10.5）。ポータルには、この設定を変える権限を与えていない。
非公開のリポジトリでは、ルールを使うのに GitHub の有料プランが要る。

ここまでで常設部分ができる。基盤（管理グループ、ポリシーなど）のデプロイは
[OPS-002](OPS-002-landing-zone-lifecycle.md) で行う。最初のデプロイが終わったら、種まきをもう一度実行して、
Entra ID のログを送り始める（同じ文書の「Entra ID のログを送る」）。

### 7. GitHub の環境に承認者を設定する（任意）

リポジトリの Settings → Environments で、apply 用の環境（`plan` 以外）に「Required reviewers」として
基盤管理者を設定すると、apply の前に、GitHub で承認が要るようになる。設定しなくてもパイプラインは動く。

変更用の ID を `main` 以外のブランチから使えないようにする設定は、要らない。ID の側で、`main` の内容で動く
apply のジョブだけを信頼している（[DES-002](../design/DES-002-control-plane.md) の 4 章）。

## 確かめる

```bash
uv run alzkit seed plan                                   # 変更が必要なもの: 0 件
uv run pytest --live tests/spec/test_tenant.py tests/spec/test_bootstrap.py
```

## うまくいかないとき

| 起きること | 原因と対処 |
|:--|:--|
| 「管理」に「いまは、初期設定の状態を確かめられません」と出る | ポータルが、キーコンテナーか GitHub につながらない。ポータルをデプロイした直後は、ロールが効くまで数分待つ。続くときは、ワークフロー「Landing zone」の `bootstrap` が成功しているか（ポータルの ID へのロール割り当て）を確かめる |
| 「GitHub App を作れませんでした」と出る | 始めてから 1 時間を過ぎたか、別の画面から戻ってきた。GitHub の Settings → Developer settings → GitHub Apps に App ができていたら削除して、やり直す |
| 「GitHub App の持ち主が、リポジトリの持ち主と違います」と出る | 別のアカウントで GitHub にサインインしていた。できた App を削除し、リポジトリの持ち主でサインインして、やり直す。組織のリポジトリなら、`github.owner_type` を確かめる |
| 「GitHub App の鍵を、キーコンテナーに取り込めませんでした」と出る | ポータルの ID に、ロール `<root_id>-portal-signing` が割り当てられていないか、まだ効いていない。できた App を削除し、数分待って、やり直す |
| GitHub が「Name is already in use」と言う | 同じ名前の App が、GitHub のどこかにある。GitHub の画面で、名前を変えて作る（名前は、何でもよい） |
| 「GitHub に、App が見つかりません」と出る | GitHub の側で、App が削除された。手順 6 を、はじめから行う。鍵は、新しいものに置き換わる |
| インストールしたのに、手順 2 のまま | インストール先に、このリポジトリが入っていない。GitHub の Settings → Applications → 作った App → Configure で、リポジトリを足す |
| ルールセットを取り込んだのに、「main が保護されていません」のまま | ルールセットが「Active」になっているか、対象が既定のブランチになっているかを確かめる。検査の名前は `Static checks`（`.github/workflows/ci.yaml` のジョブの名前）。古い方式のブランチ保護（Branches の画面）は、数えない |
| apply のジョブが `AADSTS7002131` で失敗する | 変更用の ID は、`main` の `terraform.yaml` のジョブだけを信頼する。ブランチから起動していないか、ワークフローのファイル名を変えていないかを確かめる。リポジトリの名前や持ち主を変えたときは、`config/platform.yaml` を直して、種まきをやり直す |

## やり直す、設定を変える

種まきは何度実行してもよい。手で変えられた設定は、あるべき値に戻る。
次のときは、もう一度実行する。

- `config/platform.yaml`（サブスクリプション、リポジトリ、請求先など）を変えた。
  `config/settings.yaml` の変更では、要らない（パイプラインが反映する）。ただし、切り替え項目 `sentinel` を
  変えたときは、デプロイの後に実行する（Entra ID のログを Sentinel へ送る設定を、置くか消す。下の「Sentinel を使い始める」）。
- 種まきが作るものが変わった（`src/alzkit/seed.py` の変更）。`seed plan` が差分を出す。
  新しいものを作ってから、要らなくなったものを消す。`main` にマージする前に実行する
  （マージ後のパイプラインが、新しい権限を前提に動くため）。

### Sentinel を使い始める

切り替え項目 `sentinel`（`production` では有効）で、Sentinel のワークスペースができる
（[ADR-0040](../adr/ADR-0040-sentinel.md)）。テナント全体の設定は、パイプラインの ID には変えられないので、
デプロイの後に、テナントの管理者が次の 2 つを行う。

1. 種まきを実行する（`uv run alzkit seed apply`）。Entra ID のログを、Sentinel のワークスペースへも送り始める。
2. Defender ポータル（`security.microsoft.com`）の「システム → 設定 → Microsoft Sentinel → ワークスペース」で、
   ワークスペース `law-<root_id>-sentinel-<リージョン>` を接続し、主のワークスペースにする。
   Defender for Cloud のアラートは、ここから Sentinel のインシデントに入る。

1 を忘れて、Sentinel のワークスペースに Entra ID のログが 7 日間届かないと、ポータルのお知らせ
（セキュリティ用サブスクリプション）に出る。

`sentinel` を無効に戻したときは、デプロイの後に、種まきを実行する（Entra ID の設定を消す）。
送り先のワークスペースはデプロイで消えるので、残った設定は何も送らず、費用もかからないが、残さない。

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
2. GitHub で、ポータルの App を削除する（Settings → Developer settings → GitHub Apps → 作った App → Advanced → Delete）。
   リソースグループ `rg-<root_id>-portal-<リージョン>` と `rg-<root_id>-control-<リージョン>` を削除する。
   ID と、ID へのロール割り当ても消える
   （管理グループとサブスクリプションに残った割り当ては「不明な ID」と表示されるので、削除する）。
   Entra ID の「アプリの登録」で、ポータルのアプリ登録（`<表示名> ポータル`）を削除する。
   常設部分用のサブスクリプションの「アクセス制御」→「ロール」で、ロール `<root_id>-portal-signing` を削除する。
   キーコンテナーは、削除しても 7 日は「削除済み」として残り、その間は同じ名前で作り直せない（元に戻すことはできる）。
3. 基盤用サブスクリプションを `<root_id>` の外へ移してから、管理グループ `<root_id>`、`<root_id>-canary` を削除する。
4. 管理グループの設定を既定に戻す（テナントルートの管理グループ →「設定」）。
