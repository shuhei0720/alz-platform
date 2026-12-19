---
id: DES-008
title: 詳細設計書（チームとアプリの登録）
status: draft
updated: 2026-12-19
---

# 詳細設計書（チームとアプリの登録）

利用者のチーム（Entra ID のセキュリティグループ）と、チームのアプリの登録の設計。
`entra` スタックが、`config/teams/` の定義から作る。決めたことと理由は
[ADR-0038](../adr/ADR-0038-teams-in-entra.md)、払い出しの権限は [DES-006](DES-006-vending.md)、
ID と権限の全体は [DES-002](DES-002-control-plane.md) にある。

定義からオブジェクトを作る部分（2〜9 章）と、ポータルのチームの画面と申請（10 章）を書く。
アカウントの作成とゲストの招待の申請は、まだ作っていない（11 章）。

## 1. 構成

```mermaid
flowchart LR
  FILE[config/teams/<br>sales-portal.yaml] --> ENTRA[entra スタック<br>ID: directory]
  ENTRA --> GROUP[セキュリティグループ<br>alz-team-sales-portal]
  ENTRA --> APP[アプリの登録<br>alz-app-sales-portal-web]
  APP --> SP[サービスプリンシパル]
  APP --> FIC[フェデレーション資格情報]
  PORTAL[ポータル] -. メンバーの足し引き .-> GROUP
  LZ[config/landing-zones/<br>sales-portal.yaml<br>access: team] --> VEND[landing-zones スタック]
  VEND -. 一意な名前で ID を読む .-> GROUP
  VEND --> RBAC[サブスクリプションの<br>ロール割り当て]
  RBAC -. 相手 .-> GROUP
```

## 2. 定義

1 ファイルが 1 チーム。ファイル名がチームの名前（小文字の英数字とハイフン、3〜20 文字）。
スキーマは `schemas/team.schema.json`。

```yaml
display_name: 営業ポータルの開発チーム
description: 営業ポータルを作り、運用する。
admins:                       # チームの管理者（UPN）。1〜10 人
  - sato@contoso.example
applications:                 # 任意。20 個まで
  - name: web                 # チームの中で一意
    display_name: 営業ポータル
    web_redirect_uris:        # サーバーで動くアプリ（https だけ）
      - https://sales-portal.contoso.example/.auth/login/aad/callback
    spa_redirect_uris: []     # ブラウザーで動くアプリ
    federated_credentials:    # 任意。10 個まで。シークレットの代わり
      - name: github-production
        github:
          repository: contoso/sales-portal
          environment: production
      - name: batch
        managed_identity: 00000000-0000-0000-0000-000000000000   # マネージド ID のオブジェクト ID
```

検証（`uv run alzkit validate`）が、スキーマのほかに次を確かめる。

- アプリの名前と、アプリの中の資格情報の名前が重ならない。
- 同じアプリに、同じ相手（リポジトリと環境、またはマネージド ID）を 2 回書かない。
- 払い出しの定義の `access` の `team` が、定義のあるチームを指す。

## 3. 名前

| もの | 名前 | 例 |
|:--|:--|:--|
| グループ（表示名、一意な名前、メールのニックネーム） | `<root_id>-team-<チーム>` | `alz-team-sales-portal` |
| グループの説明 | 定義の `display_name` | 営業ポータルの開発チーム |
| アプリの登録の一意な名前 | `<root_id>-app-<チーム>-<アプリ>` | `alz-app-sales-portal-web` |
| アプリの登録の表示名 | 定義の `display_name` | 営業ポータル |
| アプリの登録のタグ | `<root_id>-team-<チーム>` | チームのアプリを探すのに使う |

名前の頭（`team_group_prefix`、`application_name_prefix`）は `modules/config` の出力 `entra_names` と、
`src/alzkit/naming.py` が同じ規則で組み立てる（`tests/unit/test_terraform_parity.py`）。

## 4. 作るもの

| もの | 中身 | 変えたとき |
|:--|:--|:--|
| グループ | セキュリティグループ（メールなし）。所有者は directory の ID とポータルの ID | 表示名と説明は、定義どおりに戻す（`msgraph_update_resource`）。所有者は作るときだけ付ける |
| アプリの登録 | 自分のテナントだけ（`AzureADMyOrg`）。リダイレクト URI。暗黙的な付与は使わない。所有者は directory の ID だけ | 定義どおりに戻す |
| サービスプリンシパル | アプリの登録の、テナントの中での実体（サインインに要る） | アプリの登録を作り直したときだけ作り直す |
| フェデレーション資格情報 | GitHub Actions の環境か、マネージド ID を信頼する。対象は `api://AzureADTokenExchange` | 定義どおりに戻す |

作らないもの。

- シークレットと証明書。アプリの登録の所有者は directory の ID だけなので、チームの人は足せない。
- グループのメンバー。チームの管理者がポータルで足し引きする。Terraform は見ない。
- API の権限（Microsoft Graph の委任された権限など）と、その同意。要るときは、基盤管理者が Entra 管理センターで与える。

GitHub Actions の資格情報の subject は、リポジトリと環境から決まる（`repo:<持ち主>/<リポジトリ>:environment:<環境>`）。
2026-07-15 以降に作ったリポジトリは、持ち主とリポジトリの ID を含む形になるので、定義に `owner_id` と
`repository_id` を書く（`repo:<持ち主>@<ID>/<リポジトリ>@<ID>:environment:<環境>`）。

## 5. ID と権限

Graph の権限（アプリケーションの権限）は、種まきが与える（`src/alzkit/seed.py`）。ほかの権限は外す。

| ID | Graph の権限 | 使う場面 |
|:--|:--|:--|
| directory | `Application.Read.All`、`Application.ReadWrite.OwnedBy`、`Group.Create`、`User.ReadBasic.All` | `entra` の apply。作れるのはグループとアプリの登録。変えられるのは、自分が所有者のものだけ |
| plan | `Application.Read.All`、`Group.ReadBasic.All`、`User.ReadBasic.All` | すべてのスタックの plan（読むだけ） |
| vending | `Group.ReadBasic.All` | `landing-zones` の apply。チームのグループの ID を読むだけ |
| ポータルの ID | `Application.Read.All`、`Group.Create`、`Group.ReadBasic.All`、`User.Create`、`User.Invite.All`、`User.ReadBasic.All` | チームのグループのメンバーの足し引き（所有者のグループだけ）。アカウントの作成とゲストの招待 |

- directory は種まきが作り、`main` の GitHub の環境 `directory` だけを信頼する。Azure では、自分とポータルの ID の
  閲覧者と、自分の state だけを持つ（`stacks/bootstrap/roles.tf`）。グループの所有者にするため、2 つの ID の
  オブジェクト ID を、命名規則で決まるリソース ID から読む。
- vending とポータルの ID は、最初のデプロイで bootstrap スタックが作る。Graph の権限は、その後の種まきで与える。

### テナントの既定

種まきが、テナントの既定の利用者の権限（`authorizationPolicy`）を、次のように変える。

| 項目 | 値 | 理由 |
|:--|:--|:--|
| セキュリティグループの作成 | 利用者は作れない | チームは申請で作る |
| アプリの登録の作成 | 利用者は作れない | アプリの登録は申請で作る。シークレットのあるアプリを作らせない |
| テナントの作成 | 利用者は作れない | |
| ゲストの招待 | 管理者と、ゲストの招待元のロールを持つ人だけ | ゲストは申請で招待する（ポータルが、アプリの権限で招待する） |

Microsoft 365 グループの作成は、Entra ID P1 がないと制限できない。利用者が作れるが、基盤のグループとは名前の頭で区別できる。

## 6. 払い出しとの結び付き

払い出しの定義の `access` に、チームかオブジェクト ID を書く。

```yaml
access:
  - team: sales-portal
    role: contributor
  - principal_id: 00000000-0000-0000-0000-000000000000
    principal_type: User
    role: reader
```

- 払い出しのスタックは、チームのグループの ID を、一意な名前（`uniqueName eq '<root_id>-team-<チーム>'`）で
  Graph から読む。entra の state は読まない（[DES-001](DES-001-architecture.md) の 4 章）。
- ロール割り当ての名前は、チームとロールから決まる。グループを作り直しても、名前は変わらず、相手だけ変わる。
- 同じ申請でチームを足したときは、PR の plan の時点ではグループがないので、そのチームの割り当ては plan に出ない。
  マージの後は、`entra` が `landing-zones` より先に apply されるので、グループがある。

## 7. 変える、消す

| すること | 起きること |
|:--|:--|
| チームの表示名や説明を変える | グループの説明が変わる。グループの名前は変わらない |
| チームの管理者を変える | ポータルでの、メンバーを変える権限が変わる。テナントにいない UPN を書くと、plan が失敗する |
| チームの名前（ファイル名）を変える | 別のチームとして作り直す。メンバーとロールの割り当ては引き継がれない。古いグループの削除には、下の許可が要る |
| チームを消す | グループを消す。メンバーと、そのグループへのロールの割り当ては失われる。払い出しの定義から先に外す（検証が、ないチームを指す `access` を通さない）。下の許可が要る |
| アプリを足す、変える | アプリの登録を作る、定義どおりに変える |
| アプリを消す | アプリの登録、サービスプリンシパル、資格情報を消す。アプリの登録は 30 日間「削除済みの項目」に残る。下の許可が要る |
| 消したアプリを定義に戻す | 削除済みの項目に残っている同じ名前のアプリを、完全に消してから作る（復元しない）。アプリケーション ID は新しくなる |
| 基盤を削除する | このスタックは削除しない（`config/stacks.yaml` の `kept`）。チームとアプリは残る |

チームのグループ（消すとメンバーが失われる）とアプリの登録（作り直すとアプリケーション ID が変わる）は、
plan の検査が削除と作り直しを止める（NFR-OPS-03、ほかの保護対象と同じ）。コードの変更で全チームが作り直しになる
事故も、ここで止まる。意図して消すときは、同じ PR で `config/destroy-allowlist.yaml` に期限つきの許可を書く。

```yaml
allow:
  - address: msgraph_resource.team["sales"]
    until: 2027-01-31
    reason: 営業チームをやめる
  - address: msgraph_resource.application["sales/web"]
    until: 2027-01-31
    reason: アプリの登録をやめる
```

グループの説明の変更（`msgraph_update_resource`）と、削除済みの項目の片付け（`msgraph_resource_action`）は、
state から外れても Entra では何も消えないので、許可は要らない。

削除済みの項目の片付けは、アプリごとに 1 つの操作（`msgraph_resource_action`）で行う。アプリを作るときに一度だけ動き、
同じ名前のアプリが削除済みの項目にあれば完全に消し、なければ削除済みの項目を読むだけで終わる。その後は何もしない
（state に残るが、差分にはならない）。

Graph の反映の遅れに合わせて、次を再試行する。

| 場面 | 断られ方 |
|:--|:--|
| 同時の書き込み | `concurrent requests` |
| 作った直後のグループの説明の変更 | 403（`Authorization_RequestDenied`）。30 秒ほど |
| アプリの登録を作った直後のサービスプリンシパル | アプリがまだ見えない |
| 同じアプリへの、資格情報の同時の追加 | 「同じ値のプロパティがある」。本当の重複は、検証が先に止める |

基盤が作ったグループとアプリの登録は、Entra 管理センターで消さない。グループは、手で消しても次の実行で作り直す
（メンバーは戻らない）。アプリの登録は、削除済みの項目に残っている間は同じ名前で作れず、apply が失敗する。
Entra 管理センターの「アプリの登録」→「削除されたアプリケーション」で完全に消すと、次の実行で新しく作る
（[OPS-004](../operations/OPS-004-vending.md)）。復元はしない。復元したアプリは state に戻せず、apply が失敗し続ける。

## 8. パイプライン

| パイプライン | 動くとき | 順序 |
|:--|:--|:--|
| 基盤（`landing-zone.yaml`） | ほかのスタックと同じ | `policy` の後、`landing-zones` の前 |
| 払い出し（`vending.yaml`） | `config/teams/` が変わったときだけ | `landing-zones` の前。チームの変更がなければ飛ばす |

- `config/teams/` の変更は、ポータルの申請（10.5）か、基盤管理者の PR で出す。
- plan の検査は、このスタックが `config/stacks.yaml` の `resource_types` にある種類
  （`Microsoft.Graph/applications`、`.../federatedIdentityCredentials`、`Microsoft.Graph/directory/deletedItems`、
  `Microsoft.Graph/groups`、`Microsoft.Graph/servicePrincipals`）だけを扱うことを確かめる。
  Graph の種類は、URL から ID とキーを除いて決める（`src/alzkit/plan.py` の `graph_type`）。

## 9. テスト

| テスト | 確かめること |
|:--|:--|
| `tests/unit/test_validate.py` | 定義のスキーマ、名前の重なり、払い出しの `access` が指すチーム |
| `tests/unit/test_seed.py` | ID ごとの Graph の権限（ほかは外す）、テナントの既定、directory の ID の信頼 |
| `tests/unit/test_plan.py` | Graph のリソースの種類の決め方 |
| `tests/unit/test_ci.py` | パイプラインの順序と、チームの変更のときだけ動くこと |
| `tests/spec/test_entra.py` | グループとアプリの登録が定義どおりで、定義にないものがないこと。所有者、シークレットがないこと、Graph の権限 |
| `tests/spec/test_bootstrap.py` | directory の ID の Azure のロール |
| `tests/spec/test_landing_zones.py` | 払い出しの `access` のチームに、ロールが付いていること |
| `tests/unit/portal/test_teams.py` | ポータルの、見える範囲、メンバーの足し引きと履歴、権限、反映の遅れの扱い |
| `tests/unit/portal/test_team_requests.py` | チームの申請（新しいファイル、名前の重なり、テナントにいない管理者、アプリの登録を消せないこと） |
| `tests/e2e/test_screens.py` | チームの画面（足し引き、見える範囲、権限の付与でチームを選ぶ、チームとアプリの登録の申請、スマートフォン） |
| `tests/e2e/test_deployed.py` | 実物のポータルが Graph でチームを読み、チームの外の ID には見せず、変えさせないこと |

## 10. ポータルのチームの画面

メニューの「チーム」に、チームの一覧と、チームごとの画面を出す（FR-PRT-29）。
メンバーの足し引きは申請にせず、ポータルが Graph でグループを直接変える（FR-IAM-07。FR-PRT-04 の唯一の例外）。
理由は [ADR-0038](../adr/ADR-0038-teams-in-entra.md)。

### 10.1 読むもの

| 表示 | 読む先 |
|:--|:--|
| チーム、チームの管理者、アプリ | 定義（`config/teams/`）。ポータルのイメージに入っているもの |
| グループ | `groups(uniqueName='<root_id>-team-<名前>')` |
| メンバー | `groups/{id}/members`（表示名とサインインの名前。ユーザーでないもの（入れ子のグループなど）は種類を付けて出し、ポータルからは外さない） |
| チームの管理者 | `users/{UPN}`。オブジェクト ID を得て、サインインした人と比べる |
| アプリのクライアント ID | `applications(uniqueName='<root_id>-app-<チーム>-<アプリ>')` |
| ロールを付けている払い出し | 払い出しの定義の `access` の `team`（廃止したものは出さない） |
| 足し引きの履歴 | ポータルの記録（区分 `team-<名前>`。新しいものから 20 件） |

読んだものは 1 分覚えておく。ポータルが自分で足し引きした分は、すぐ画面に出す（10.4）。

### 10.2 見える範囲と、変えられる人

| 人 | 見えるチーム | メンバーを変えられる |
|:--|:--|:--|
| 基盤管理者 | すべて | すべて |
| チームの管理者 | 自分が管理者のチーム | 自分が管理者のチーム |
| メンバー | 自分がメンバーのチーム | できない |
| ほかの人 | なし（チームの画面は 404） | できない |

- 変えられるかは、API がもう一度確かめる。画面のボタンを隠すだけにしない。
- 足す人は、名前かサインインの名前の先頭の 2 文字以上で、テナントのユーザーから探す（10 人まで）。
  入力の `'` は、Graph のフィルターの中で `''` にする。

### 10.3 足す、外す

| 操作 | Graph | 断られたとき |
|:--|:--|:--|
| 足す | `POST groups/{id}/members/$ref` | もうメンバーなら、何もしない（400 の「すでにある」も成功として扱う） |
| 外す | `DELETE groups/{id}/members/{人}/$ref` | 404 は、足した直後でまだ外せない（1 分ほど）。待つように伝える（409） |
| 足す、外す | | 403 か 404 は、ポータルがグループの所有者でない。変えさせないと伝える（409） |

- ポータルの ID が変えられるのは、所有者になっているチームのグループだけ（`Group.Create` で作ったグループの所有者。
  [DES-002](DES-002-control-plane.md)）。手で作ったグループには、足し引きできない。
- グループがまだないチーム（定義をマージした直後）は、画面に「まだ Entra ID にありません」と出し、足し引きを止める。
- 足し引きは、ポータルの記録に残す（いつ、誰が、足したか外したか、相手）。チームの画面の履歴に出す。

### 10.4 反映の遅れ

実環境で確かめた、Graph の遅れ。

| 場面 | 起きること | ポータルの扱い |
|:--|:--|:--|
| 足した直後に外す | 1 分ほど、404 で断られる | 「1 分ほど待って」と伝える |
| 足した、外した直後に一覧を読む | 古い一覧が返る | ポータルが自分で足し引きした分を、3 分間、一覧に重ねて出す |
| 足した人の Azure の権限 | グループへのロールの割り当てが、その人に効くまで数分かかる | 画面には出さない（Azure の遅れ） |

見本（`--demo`）では、Graph を、同じ断り方をする見本に置き換える（`src/alzportal/demo_teams.py`）。
見本では、申請が適用されてから、グループとアプリの登録ができる（マージの直後は、まだない）。

### 10.5 チームとアプリの登録の申請

チームの定義は、ほかの定義と同じく、申請 → PR → 検査 → 基盤管理者の承認（マージ）→ パイプラインの適用で変える
（FR-IAM-10、[DES-007](DES-007-portal.md) の 10 章）。

| 種類 | 変える項目 | 出せる人 |
|:--|:--|:--|
| チームの作成 | 新しいファイル（名前、表示名、説明、チームの管理者、アプリの登録） | サインインした人。チームの管理者の欄には、はじめに申請する人が入る |
| チームの変更 | `display_name`、`description`、`admins` | そのチームの管理者と基盤管理者 |
| アプリの登録 | `applications` | 同上 |

- チームの画面から始めると、対象のチームを選んだ状態で開く。チームの一覧には、チームの作成への入口がある。
- 提出のときに、CI と同じ検証に加えて、次を確かめる。
  - 新しく書いたチームの管理者が、テナントにいるか（`users/{UPN}`）。いなければ、plan が失敗するので、先に断る。
    Graph を読めないときは、確かめずに進める（plan が確かめる）。
  - いまあるアプリの登録を、消していないか（名前を変えることも、消すことになる）。消すと、アプリケーション ID が
    戻らず、plan の検査も許可（7 章）を求める。申請では受け付けず、問い合わせてもらう。
- 新しいチームの名前が、いまあるチームと重なると断る。同じ名前のチームを作る申請が進行中なら、後から出したほうを断る。
- ポータルの PR が変えてよい場所に、`config/teams/` を足した（`.github/workflows/ci.yaml` の最初の手順）。
  ポータルが乗っ取られたときに変えられる範囲は、[DES-007](DES-007-portal.md) の 10.5 にある。
- マージの後は、払い出しのパイプラインが、`entra` スタックでグループとアプリの登録を作る（8 章）。
  申請の画面は、その実行が終わると「適用が終わりました」になる。

## 11. まだ作っていないもの

- アカウントの作成とゲストの招待の申請。
