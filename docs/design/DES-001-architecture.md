---
id: DES-001
title: 基本設計書（全体方式）
status: draft
audience: platform
updated: 2026-12-17
---

# 基本設計書（全体方式）

[要件定義書](../requirements/REQ-001-requirements.md)を満たすための全体の方式を定める。
スタックごとの詳細は、各フェーズで詳細設計書として追加する。判断の理由は[設計判断の記録](../adr/)にある。

## 1. 全体像

```mermaid
flowchart TB
  subgraph repo["このリポジトリ"]
    config["config/ (YAML)"]
    stacks["stacks/ (Terraform)"]
    docs["docs/"]
  end

  subgraph platform["基盤"]
    mg["管理グループ / ポリシー"]
    mgmt["管理: ログ基盤"]
    sec["セキュリティ: Sentinel"]
    conn["接続: AVNM / ハブ / DNS"]
  end

  subgraph lz["払い出したサブスクリプション（申請のたびに増える）"]
    lz1["ワークロード A"]
    lz2["ワークロード B"]
  end

  user["利用者"] --> portal["ポータル / エージェント"]
  portal -- "申請を PR にする" --> repo
  admin["基盤管理者"] -- "レビューと承認" --> repo
  repo -- "CI/CD (OIDC)" --> platform
  repo -- "CI/CD (OIDC)" --> lz
  conn -- "接続・ルート・DNS" --> lz
  mg -- "ポリシー" --> lz
```

## 2. リポジトリの構成

| 場所 | 内容 |
|:--|:--|
| `config/` | 入力のすべて。`platform.yaml`、`profiles/`、払い出しの定義 |
| `schemas/` | 入力と文書の見出し情報の JSON Schema。ポータルのフォームもここから作る |
| `modules/config/` | 設定を読み、切り替え項目を解決する Terraform モジュール。全スタックが使う |
| `stacks/` | Terraform のスタック（フェーズ 1 以降で追加） |
| `lib/` | ALZ のポリシーライブラリへの上書き（フェーズ 1 で追加） |
| `src/alzkit/` | Python のツール。設定と文書の検証、plan の検査、実環境テスト用のクライアント |
| `tests/unit/` | Azure に接続しない単体テスト |
| `tests/plan/` | plan の検査 |
| `tests/spec/` | 実環境テスト |
| `portal/` | セルフサービスポータル（フェーズ 5 で追加） |
| `docs/` | 文書 |

## 3. 設定とプロファイル

入力は `config/platform.yaml` と、払い出しの定義だけにする。
高額な部品や任意の機能は切り替え項目にし、プロファイルが既定値を与える。

値は次の順に上書きされる。

1. プロファイル（`config/profiles/<名前>.yaml`）の既定値
2. `platform.yaml` の `toggle_overrides`（全体）
3. `platform.yaml` の `regions.<リージョン>.toggle_overrides`（そのリージョンだけ。リージョン単位の項目に限る）

<!-- generated:toggles:start -->
| 項目 | キー | free | production | リージョン単位の上書き | 説明 |
|:--|:--|:--|:--|:--|:--|
| Azure Firewall | `firewall` | 無効 | 有効 | できる | ハブに Azure Firewall を置く。無効のリージョンには Corp の払い出しをしない。 |
| Azure Firewall の SKU | `firewall_sku` | Standard | Premium | できる | firewall が有効なときに使う SKU。 |
| Azure Bastion | `bastion` | 無効 | 有効 | できる | ハブに Azure Bastion を置く。 |
| Azure Bastion の SKU | `bastion_sku` | Standard | Premium | できる | bastion が有効なときに使う SKU。Developer はピアリング先に届かないため選べない。 |
| DNS Private Resolver | `dns_private_resolver` | 無効 | 有効 | できる | オンプレミスとの名前解決と、Foundry Agent Service を閉域で使う払い出しに必要。 |
| ExpressRoute ゲートウェイ | `expressroute_gateway` | 無効 | 有効 | できる | ハブに ExpressRoute ゲートウェイを置く。 |
| VPN ゲートウェイ | `vpn_gateway` | 無効 | 有効 | できる | ハブに VPN ゲートウェイを置く。 |
| DDoS 保護 | `ddos_protection` | none | network | できない | none: なし / ip: パブリック IP 単位 / network: DDoS ネットワーク保護プラン。 |
| Microsoft Sentinel | `sentinel` | 無効 | 有効 | できない | セキュリティ用サブスクリプションのワークスペースで Sentinel を有効にする。 |
| Defender for Cloud の有料プラン | `defender_paid_plans` | 無効 | 有効 | できない | 無効のときは無料の基本機能だけを使う。 |
| ログのリージョン複製 | `log_replication` | 無効 | 無効 | できない | Log Analytics ワークスペースをもう一方のリージョンに複製する。VM Insights・Container Insights と併用できない。 |
| 不変ストレージへのログ書き出し | `log_immutable_export` | 無効 | 有効 | できない | テーブルの長期保持に加えて、不変ストレージへ書き出す。 |
| Network Security Perimeter | `network_security_perimeter` | 無効 | 有効 | できない | 基盤の PaaS（ワークスペース、ストレージ）を Network Security Perimeter で囲む。 |
| Traffic Analytics | `traffic_analytics` | 無効 | 有効 | できない | VNet フローログを Traffic Analytics で分析する。 |
| セルフサービスポータル | `portal` | 有効 | 有効 | できない | 申請と文書閲覧のためのポータルを置く。 |
| 問い合わせエージェント | `portal_agent` | 有効 | 有効 | できない | ポータルに問い合わせエージェントを置く。portal が有効なときだけ有効にできる。 |
<!-- generated:toggles:end -->

この解決は Terraform（`modules/config`）と Python（`alzkit.config`）の両方に実装がある。
Terraform はデプロイに、Python は検証・テスト・ポータルに使う。
項目の定義は `schemas/toggles.schema.json` だけに置き、両方がそこから読む。
結果が一致することは `tests/unit/test_terraform_parity.py` で確認する。

## 4. スタックと state

state はスタックごとに分ける。あるスタックの失敗や誤操作が、ほかのスタックに及ばないようにするため。

| スタック | 内容 | apply 用の ID |
|:--|:--|:--|
| `bootstrap` | state 用のストレージ、CI 用の ID とフェデレーション、ロール割り当て、ポータルのアプリ登録 | bootstrap |
| `management-groups` | 管理グループ階層、既定の配置先、AVNM 用のリソースプロバイダー登録 | governance |
| `policy` | ALZ と AMBA のポリシー。検証用の階層、本番の階層の順に適用 | governance |
| `management` | 運用ログ用のワークスペース、データ収集ルール、Azure Monitor エージェント用の ID | management |
| `security` | Sentinel 用のワークスペース、管理グループと Entra ID の診断設定 | management |
| `connectivity-global` | AVNM（IPAM プール、接続・ルーティング・セキュリティ管理の構成）、Private DNS ゾーン | connectivity |
| `connectivity-<リージョン>` | ハブ VNet、Azure Firewall、Bastion、ゲートウェイ、DNS Private Resolver | connectivity |
| `firewall-rules-<リージョン>` | ファイアウォールのルール。変更が多いので state を分ける | connectivity |
| `landing-zones` | 払い出し。1 件につき state 1 つ | vending |
| `portal` | ポータル、問い合わせエージェント | management |

スタック間の値の受け渡しは、次の 2 つで行う。ほかのスタックの state は読まない。

- 命名規則から組み立てたリソース ID
- 実環境の読み取り（ファイアウォールのプライベート IP、IPAM が割り当てたアドレスなど、実行時に決まる値）

## 5. ID と権限

| ID | 使う場面 | 権限の概要 |
|:--|:--|:--|
| plan | すべてのスタックの plan（PR） | 最上位の管理グループの閲覧者と、state の読み書き |
| bootstrap | `bootstrap` の apply | ロール割り当ての作成（割り当てられるロールを条件で制限）、管理用サブスクリプションでのリソース作成 |
| governance | `management-groups`・`policy` の apply | 管理グループとポリシーの管理、ポリシーのマネージド ID へのロール割り当て（条件で制限） |
| management | `management`・`security`・`portal` の apply | 管理用・セキュリティ用サブスクリプションでのリソース管理 |
| connectivity | 接続系スタックの apply | 接続用サブスクリプションでのリソース管理 |
| vending | `landing-zones` の apply | サブスクリプションの作成、払い出したサブスクリプションの初期構成 |

- どの ID もシークレットを持たず、GitHub Actions の OIDC で認証する。
- apply 用の ID のフェデレーションは、承認者を設定した GitHub の環境に結び付ける。PR のワークフローからは使えない。
- 人が行うのは種まきだけ。最初の ID（bootstrap）とそのフェデレーション、ロール割り当てを 1 回作る。
  それより後の `bootstrap` スタックはパイプラインが適用する。
- ロール割り当てを作れる ID（bootstrap、governance）は権限昇格の経路になる。
  割り当てられるロールを条件で絞り、承認つきの環境からしか使えないようにする。危険がなくなるわけではない。

## 6. ネットワーク

| 項目 | 方式 |
|:--|:--|
| 構成 | リージョンごとにハブ VNet を置くハブ・スポーク。Azure Virtual WAN は使わない |
| アドレス管理 | AVNM の IPAM。プールはルート、リージョン、用途の階層。スポークはサイズ指定で自動割り当て |
| ハブとスポークの接続 | AVNM の接続構成。スポークはポリシーでネットワークグループに所属させる |
| ルート | AVNM のルーティング構成。スポークの既定ルートをファイアウォールへ向ける。ファイアウォールの IP は実行時に読む |
| GatewaySubnet のルート | IPAM の割り当て結果を読み、スポークごとの正確なプレフィックスで作る。払い出しの後に接続系スタックを続けて適用する |
| 組織共通の拒否 | AVNM のセキュリティ管理ルール |
| ファイアウォール | ゾーン冗長、管理 NIC、DNS プロキシ。ポリシーはリージョンごと。払い出しごとのルールは IP グループを参照 |
| 名前解決 | スポークの DNS はファイアウォールの DNS プロキシ。Private Link 用のゾーンは 1 組を全ハブにリンクし、インターネットへのフォールバックを有効にする |
| スポークの境界 | 基盤が VNet 本体、DNS、接続、ルート、管理ルールを持つ。サブネットは基盤管理か利用者管理かを払い出しごとに選ぶ |
| フローログ | VNet フローログ |

東日本では Azure Firewall の新規デプロイが止まっている。
ファイアウォールはリージョン単位で切り替えられるので、作れるリージョンから有効にする。
ファイアウォールのないリージョンには `corp` の払い出しをしない。

## 7. 管理、監視、セキュリティ

| 項目 | 方式 |
|:--|:--|
| ワークスペース | 運用ログ用（管理用サブスクリプション）と Sentinel 用（セキュリティ用サブスクリプション）の 2 つ |
| 長期保管 | テーブルの合計保持期間。不変ストレージへの書き出しは切り替え項目 |
| アラート | AMBA。通知先は `platform.yaml` の `contacts` |
| 診断ログ | 管理グループと Entra ID の診断設定を Sentinel 用のワークスペースへ |
| Defender for Cloud | 無料の基本機能は常に有効。有料プランは切り替え項目 |
| 基盤の PaaS | 公開アクセスを閉じる。state 用のストレージは例外で、公開エンドポイントと Entra 認証で使い、適用除外を記録する |

## 8. ガバナンス

- 管理グループ階層とポリシーは、ALZ のライブラリのバージョンを固定して `alz` プロバイダーのデータソースで読み、`azapi` で適用する。
- 検証用の管理グループ階層を別に持ち、ポリシーの変更は先にそこへ適用する。
- 適用除外は期限必須。期限の 30 日前に CI が警告する。
- AI ワークロードは既存の階層に載せる。AI サービス向けのガードレールを有効にし、許可するモデルとリージョンは設定で決める。

## 9. 払い出し

払い出し 1 件を `config/` の YAML 1 ファイルで定義し、state も 1 件ごとに分ける。
構成するものは、サブスクリプション（新規作成または既存）、管理グループへの配置、ロール割り当て、予算、
VNet（IPAM から割り当て）、ファイアウォールルール用の IP グループ、リソースプロバイダーの登録、
問い合わせエージェント用の読み取り ID。

種別は「通常」と「AI 用」。AI 用は Microsoft の AI ランディングゾーンの前提に合わせ、/21 以上の VNet、
エージェント用と MCP サーバー用のサブネット、DNS Private Resolver のルールセットのリンクを含む。

詳細とスキーマはフェーズ 4 で定める。

## 10. ポータルとエージェント

### 10.1 申請の流れ

```mermaid
sequenceDiagram
  actor U as 利用者
  participant P as ポータル
  participant G as GitHub Actions
  actor A as 基盤管理者
  participant Z as Azure

  U->>P: 申請（フォームは JSON Schema から生成）
  P->>P: 検証して保存
  P->>G: 合図（ワークフローの起動だけ）
  G->>P: 申請を引き取る（OIDC）
  G->>G: YAML に変換して PR、検査、plan
  G->>P: 進捗を書き戻す
  A->>G: レビュー、マージ、apply の承認
  G->>Z: apply、実環境テスト
  G->>P: 進捗を書き戻す
  P->>U: 進捗の表示
```

- ポータルは Azure を変更する権限を持たない。申請は必ず PR になり、検査・承認・適用の経路を通る。
- ポータルが GitHub に対してできるのは、ワークフローの起動だけ。PR を作るのは GitHub Actions 側で、
  申請の内容は Actions がポータルの API から OIDC で引き取る。
- 申請者の氏名、理由、問い合わせの本文はポータルのデータベースに置く。PR には申請番号と技術的な差分だけを出す。

### 10.2 認証

| 経路 | 方式 |
|:--|:--|
| 利用者 → ポータル | Entra ID のサインイン。アプリ登録 1 つ、シークレットなし |
| ポータル → データベース、Foundry | ポータルのマネージド ID |
| エージェント → ARM MCP サーバー | Foundry のプロジェクトのマネージド ID |
| GitHub Actions → Azure、ポータルの API | OIDC |
| ポータル → GitHub | 合図専用の GitHub App。権限はワークフローの起動だけ。鍵は Key Vault に置き、ポータルはマネージド ID で署名を依頼する |

管理者か、どのサブスクリプションの所有者かは、Azure のロール割り当てで判定する。

### 10.3 エージェントが読める範囲

| 対象 | 利用者 | 基盤管理者 | 強制の方法 |
|:--|:--|:--|:--|
| このリポジトリの文書 | 読める | 読める | ポータルが実行するツール |
| 基盤の構成 | 読める | 読める | Foundry のプロジェクトのマネージド ID に付けるロール |
| 基盤のログの中身、セキュリティ用サブスクリプション | 読めない | 読める | 同上（利用者向けの ID には付けない） |
| 払い出したサブスクリプション | 自分が権限を持つものだけ | すべて | 同上（サブスクリプションごとにプロジェクトを分ける） |
| 申請、問い合わせの履歴 | 自分の分だけ | すべて | ポータルが利用者の権限で絞って返す |

ARM MCP サーバーは Foundry のプロジェクトのマネージド ID でしか認証できないので、
読める範囲を利用者ごとに変えるには、ID を分けるしかない。
払い出しのたびに、そのサブスクリプション用の Foundry のプロジェクトを作り、
マネージド ID にそのサブスクリプションと基盤の構成の読み取りだけを付ける。
ポータルは、利用者が権限を持つサブスクリプションのプロジェクトにだけつなぐ。

組み込みの閲覧者ロールはワークスペースのログも検索できる。
利用者向けの ID には、ログの検索を除いた読み取りロールを付ける。

## 11. CI/CD とテスト

| 段階 | 内容 | 実行の契機 |
|:--|:--|:--|
| 静的検査 | 書式、構文、lint、設定と文書の検証、ワークフローの検査 | PR、`main` への push |
| 単体テスト | `tests/unit`（pytest）と、モジュールの `terraform test` | 同上 |
| plan と検査 | plan を作り、`tests/plan`（pytest）で検査する。保護対象の削除・作り直しを止める | PR |
| apply | 承認を経て適用する。ポリシーは検証用の階層が先 | `main` へのマージ後 |
| 実環境テスト | `tests/spec`（pytest）。Azure Resource Manager を直接読む | apply の後、日次 |
| 差分検知 | スタックごとに plan を作り、差分があれば知らせる | 日次 |

各フェーズは、実環境テストを先に書き、実装し、テストが実環境で通ることを確認して完了とする。

## 12. 文書

文書の種類、置き場所、管理の決まりは [docs/README.md](../README.md) にある。

## 13. フェーズ

| フェーズ | 内容 |
|:--|:--|
| 0 | リポジトリの骨格、設定とスキーマ、検証ツール、テストの枠組み、静的検査の CI、文書の枠組み |
| 1 | `bootstrap`、`management-groups`、`policy` |
| 2 | `management`、`security` |
| 3 | `connectivity-global`、`connectivity-<リージョン>`、`firewall-rules-<リージョン>` |
| 4 | `landing-zones` |
| 5 | `portal`（ポータル、エージェント、文書の閲覧）、利用者ガイド |
| 6 | 運用（差分検知、修復、期限の監視）、運用手順書、障害時の手順書 |
