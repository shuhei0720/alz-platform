---
id: DES-002
title: 詳細設計書（常設部分の土台）
status: draft
audience: platform
updated: 2026-12-17
---

# 詳細設計書（常設部分の土台）

state の置き場所、CI 用の ID、パイプラインの設計。全体の方式は
[DES-001](DES-001-architecture.md)、常設部分を基盤の外に置く理由は
[ADR-0014](../adr/ADR-0014-control-plane-outside-landing-zone.md) にある。

## 1. 構成

```mermaid
flowchart TB
  subgraph GH[GitHub Actions]
    E1[環境 plan]
    E2[環境 bootstrap]
    E3[環境 governance]
  end
  subgraph CP[常設部分のサブスクリプション / rg-alz-control-jpe]
    I1[id-alz-cicd-plan]
    I2[id-alz-cicd-bootstrap]
    I3[id-alz-cicd-governance]
    ST[(state 用ストレージ<br>tfstate-スタック名)]
  end
  subgraph AZ[テナント]
    ROOT[テナントルート]
    ALZ[alz / alz-canary<br>基盤の置き場所]
    SUB[基盤用サブスクリプション]
  end
  E1 -. OIDC .-> I1
  E2 -. OIDC .-> I2
  E3 -. OIDC .-> I3
  I1 -- 読み取り --> ROOT
  I1 -- 読み取り --> ST
  I2 -- ID と state の置き場所を作る<br>ロールを割り当てる --> CP
  I3 -- 管理グループとポリシー --> ALZ
  I3 -- 配置 --> SUB
```

作る主体は 2 つある。

| 主体 | 作るもの | 実行する人 |
|:--|:--|:--|
| 種まき（`uv run alzkit seed apply`） | リソースグループ、state 用ストレージ、`bootstrap` の state コンテナー、ID `plan`・`bootstrap` と GitHub への信頼、最上位の管理グループ、管理グループの設定、2 つの ID へのロール割り当て | 人（テナントルートの所有者）。最初の 1 回 |
| `bootstrap` スタック | 残りのスタックの state コンテナー、残りの ID と GitHub への信頼、その ID へのロール割り当て | パイプライン |

種まきは Terraform を使わない。Terraform の state を置く場所そのものを作るため。
あるべき姿と実際の値を比べ、違うところだけを作成・更新する。何度実行しても結果は同じになる。

## 2. 名前

名前は設定から決まる。Terraform（`modules/config`）と Python（`alzkit.naming`）の両方に同じ規則があり、
テストが一致を確かめる。スタックは、ほかのスタックの state を読まずに、名前から ID を組み立てる。

| もの | 名前 | 例 |
|:--|:--|:--|
| リソースグループ | `rg-<root_id>-control-<主リージョンの短縮名>` | `rg-alz-control-jpe` |
| state 用ストレージ | `st<root_id>tf<サブスクリプション ID の SHA-256 の先頭 8 文字>` | `stalztfca374827` |
| state コンテナー | `tfstate-<スタック名>` | `tfstate-policy` |
| CI 用の ID | `id-<root_id>-cicd-<名前>` | `id-alz-cicd-governance` |
| GitHub の環境 | CI 用の ID の `<名前>` と同じ | `governance` |
| 最上位の管理グループ | `<root_id>`、`<root_id>-canary` | `alz`、`alz-canary` |

## 3. state 用ストレージ

| 設定 | 値 | 理由 |
|:--|:--|:--|
| 冗長性 | GZRS | ゾーン障害とリージョン障害の両方で state を失わない |
| アクセスキー | 無効 | Entra ID の認証だけを通す。キーや SAS が漏れる経路をなくす |
| 匿名アクセス | 無効 | |
| TLS | 1.2 以上、HTTPS のみ | |
| 公開の接続口 | 有効 | GitHub がホストするランナーから読み書きする。守りは Entra ID の認証と権限 |
| バージョン管理 | 有効 | 上書きされた state を戻せる |
| 論理削除 | Blob とコンテナーとも 30 日 | 削除された state を戻せる |
| 削除ロック | CanNotDelete | ストレージごと消す誤操作を止める |

state はスタックごとにコンテナーを分ける。ロックは Blob のリースで行われる。

## 4. ID と権限

どの ID もシークレットを持たない。GitHub Actions がジョブに発行する OIDC トークンを、
Entra ID がマネージド ID のトークンに交換する。信頼する相手は、ID ごとに 1 つだけ。

```text
issuer:   https://token.actions.githubusercontent.com
subject:  repo:<所有者>@<所有者の ID>/<リポジトリ>@<リポジトリの ID>:environment:<環境名>
audience: api://AzureADTokenExchange
```

subject に所有者とリポジトリの ID を含むので、名前を取り直した別のリポジトリは同じ subject を名乗れない。

| ID | 権限 | 範囲 | 条件 |
|:--|:--|:--|:--|
| plan | 閲覧者 | テナントルートの管理グループ | |
| plan | ストレージ BLOB データ閲覧者 | state 用ストレージ | |
| bootstrap | ロールベースのアクセス制御の管理者 | `alz`、`alz-canary`、基盤用サブスクリプション 4 つ、常設部分のサブスクリプション | 割り当て先はサービスプリンシパルだけ |
| bootstrap | マネージド ID 共同作成者 | 常設部分のリソースグループ | |
| bootstrap | ストレージ BLOB データ共同作成者 | state 用ストレージ | |
| governance | 管理グループ共同作成者、リソース ポリシー共同作成者 | `alz`、`alz-canary` | |
| governance | ロールベースのアクセス制御の管理者 | `alz`、`alz-canary`、基盤用サブスクリプション 4 つ | 下の 3 つをすべて満たす割り当てだけ |
| governance | ストレージ BLOB データ共同作成者 | `tfstate-management-groups`、`tfstate-policy` | |

governance がロールを割り当て・削除できるのは、次をすべて満たす場合だけ。

1. 割り当て先がサービスプリンシパル（ポリシーのマネージド ID）である。人やグループには割り当てられない。
2. ロールが `config/policy-roles.yaml` にある。ALZ のポリシーが修復に使うロールの一覧。
3. 割り当て先が CI 用の ID ではない。自分やほかの CI 用の ID の権限を広げられない。

設計上の判断。

- plan は読み取り専用なので、state のロックを取れない。PR の plan はロックを取らずに実行する。
- state がまだないスタックでは、`terraform init` が空の state を書き込もうとして、読み取り専用の ID では失敗する。
  plan のジョブは state の有無を先に確かめ、なければ手元の空の state から plan を作る。
  state を最初に作るのは、apply のジョブ（スタック用の ID）。
- どの CI 用の ID にも、所有者とユーザー アクセス管理者を与えない。plan の検査と実環境テストが確かめる。
- テナントルートにロールを割り当てる権限は、どの ID にも与えない。権限の範囲は、
  種まきが作った最上位の管理グループ（`alz`、`alz-canary`）と、決まったサブスクリプションに限る。
- bootstrap は、ID を作ってロールを割り当てられる。条件で絞っても、権限昇格の経路として残る。
  `stacks/bootstrap` の変更は、ほかの変更より慎重にレビューする。

### 残る危険

- `config/policy-roles.yaml` には所有者とユーザー アクセス管理者がある（ALZ の Defender for Cloud の構成と
  監視エージェントの配布のポリシーが使う）。governance は、ポリシーの定義と割り当てを書き換えられるので、
  ポリシーのマネージド ID を通じて、`alz` の下でできることが広い。ALZ の方式に伴う性質で、なくせない。
- GitHub の環境に承認者を設定していない間は、リポジトリに書き込める人が、ブランチのワークフローから
  環境を名乗って ID を使える。承認者と、環境を使えるブランチの制限を設定することを勧める
  （[OPS-001](../operations/OPS-001-initial-setup.md)）。

## 5. テナント全体の管理グループの設定

種まきが設定する。基盤を削除しても残す。

| 設定 | 値 | 理由 |
|:--|:--|:--|
| 新しいサブスクリプションの既定の配置先 | `alz` | 管理グループを指定せずに作られたサブスクリプションが、階層の外に置かれない |
| 管理グループの作成に権限を求める | 有効 | 既定では、テナントのだれでも管理グループを作れる |

## 6. パイプライン

スタックの一覧は `config/stacks.yaml` にある。上から順にデプロイし、下から順に削除する。

| ワークフロー | 内容 |
|:--|:--|
| `terraform.yaml` | 1 つのスタックの plan、apply、実環境テスト。ほかのワークフローから呼び出す |
| `control-plane.yaml` | 常設部分のスタック。PR で plan、`main` へのマージで apply |

1 つのスタックの流れ。

```mermaid
flowchart LR
  P[plan<br>ID: plan<br>ロックなし] --> C1[plan の検査]
  C1 -->|差分あり かつ main| A[plan を作り直す<br>ID: スタック用]
  A --> C2[plan の検査]
  C2 --> AP[apply]
  AP --> S[実環境テスト<br>ID: plan]
```

- plan のジョブは、apply 用の ID のクライアント ID を Azure から読んで、apply のジョブへ渡す。
  クライアント ID は秘密ではない。設定ファイルに書くのは plan 用の ID のものだけ（`config/seed.yaml`）。
- apply のジョブは plan を作り直す。plan のジョブの後に実環境が変わっていても、
  検査を通ったものだけが適用される。plan のファイルは成果物として保存しない（公開リポジトリのため）。
- apply するのは `main` だけ。ほかのブランチから手動で実行すると plan になる。
- フォークと Dependabot の PR では、Azure に接続するジョブを実行しない。
- Azure に接続するジョブでは、ほかの実行が作ったキャッシュを使わない。

### plan の検査（`tests/plan`）

| 検査 | 対象のスタック |
|:--|:--|
| 作り直すと影響が大きい種類のリソースを、許可なく削除・作り直ししない | すべて |
| CI 用の ID に、所有者に相当するロールを与えない | `bootstrap` |
| ロールを割り当てる権限は、必ず条件つきで与える | `bootstrap` |
| ポリシーのマネージド ID に割り当てるロールが、`config/policy-roles.yaml` にある | `policy` |

### 実環境テスト（`tests/spec/test_bootstrap.py`）

state 用ストレージの設定、スタックごとの state コンテナー、ID が信頼する相手、
ID が持つロール割り当てが設計とちょうど一致すること（余分がないこと）、
ロールを割り当てる権限の条件、管理グループの設定を確かめる。

## 7. スタックを足すとき

1. `config/stacks.yaml` に 1 行足す（名前、apply 用の ID、区分）。
2. 新しい ID を使うなら、`stacks/bootstrap/roles.tf` にその ID の権限を書く。
3. `stacks/<名前>/` を作る。backend は `azurerm` を空で宣言する（置き場所はパイプラインが渡す）。
4. `tests/spec/test_<名前>.py` に、デプロイ後の仕様を書く。
5. ワークフローにジョブを足す。
