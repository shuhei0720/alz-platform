# alz-platform

Azure の基盤（管理グループ、ポリシー、共有ネットワーク、ログ基盤）を Terraform で構築・運用し、
社内の利用者がセルフサービスで Azure を使い始められるようにするためのリポジトリ。

学習と検証に使う環境なので、基盤は何度も作っては消す。
セルフサービスポータルと、パイプラインの土台（state、CI 用の ID）は常設部分として基盤の外に置き、
基盤のデプロイと削除はポータルの管理者用の画面から起動する。

## いまの状態

**フェーズ 2（管理グループ、ポリシー）は、デプロイと削除を実環境で確認済み。フェーズ 3（ログ基盤、セキュリティ）を作成中。**

| フェーズ | 内容 | 状態 |
|:--|:--|:--|
| 0 | リポジトリの骨格、設定とスキーマ、検証ツール、テストの枠組み、静的検査の CI、文書の枠組み | 完了 |
| 1 | 常設部分の土台（種まき、CI 用の ID、スタックを plan・apply するパイプライン） | 完了 |
| 2 | 管理グループ、ポリシー、基盤全体のデプロイと削除のワークフロー | デプロイ、再実行で差分なし、削除を実環境で確認済み。削除後の再デプロイを確認中 |
| 3 | ログ基盤、セキュリティ（Defender for Cloud） | 作成中（ログの保存先、通知、予算、ポリシーの修復、管理グループのログまで） |
| 4 | ネットワーク | 未着手 |
| 5 | サブスクリプションの払い出し | 未着手 |
| 6 | セルフサービスポータル（申請、管理者用の画面、構成図、費用と準拠のダッシュボード、問い合わせエージェント、定期通知）、利用者ガイド | 未着手 |
| 7 | 模擬利用者とサンプルアプリでの通しの確認、運用（差分検知、修復、期限の監視） | 未着手 |

## 文書

要件、設計、設計判断の理由は [docs/](docs/README.md) にある。最初に読むなら次の 3 つ。

- [要件定義書](docs/requirements/REQ-001-requirements.md)
- [基本設計書](docs/design/DES-001-architecture.md)
- [初期構築の手順（種まき）](docs/operations/OPS-001-initial-setup.md)
- [基盤のデプロイと削除の手順](docs/operations/OPS-002-landing-zone-lifecycle.md)

## 構成

| 場所 | 内容 |
|:--|:--|
| `config/` | 入力のすべて。`platform.yaml`、切り替え項目の既定値（`profiles/`）、スタックの一覧（`stacks.yaml`）、管理グループの階層（`management-groups.yaml`）、ポリシーの設定（`policy.yaml`）、ログの保持と取り込み上限（`logging.yaml`） |
| `schemas/` | 入力と文書の見出し情報の JSON Schema |
| `modules/config/` | 設定を読んで切り替え項目を解決する Terraform モジュール |
| `modules/policy/` | ポリシーの定義、割り当て、修復用の ID へのロール割り当て |
| `lib/` | `alz` プロバイダーが読むライブラリ（ALZ ライブラリの版の指定、階層の定義、この基盤だけのポリシー） |
| `stacks/` | Terraform のスタック。state はスタックごとに分ける |
| `src/alzkit/` | Python のツール（設定と文書の検証、種まき、plan の検査、パイプラインの補助） |
| `tests/unit/` | 単体テスト。Azure に接続しない |
| `tests/plan/` | plan の検査 |
| `tests/spec/` | 実環境テスト。デプロイ後の Azure を直接読んで確かめる |
| `docs/` | 文書 |
| `.github/workflows/` | 静的検査の CI、常設部分のパイプライン、基盤のデプロイと削除のパイプライン |

## 設定

`config/platform.yaml` に、テナント、基盤用のサブスクリプション、常設部分用のサブスクリプション、リージョン、プロファイルを書く。
リポジトリを公開しているので、ここに書いた ID とメールアドレスは誰でも読める。

プロファイルは 2 つある。部品ごとの違いは[基本設計書の 3 章](docs/design/DES-001-architecture.md)にある。

| プロファイル | 内容 | 月額の目安（2026 年 12 月の定価） |
|:--|:--|:--|
| `free` | 高額な部品（Azure Firewall、ゲートウェイ、Bastion など）を置かない | 約 50〜60 ドルと、VNet つきの払い出し 1 件あたり約 15 ドル |
| `production` | すべての部品を置く | 約 7,800 ドルと、ログの従量分 |

## 検査とテスト

必要なもの: [uv](https://docs.astral.sh/uv/)、Terraform 1.17 以上、[TFLint](https://github.com/terraform-linters/tflint)（なくても動くが、その検査は飛ばす）。

```bash
uv sync
```

```bash
uv run ruff format --check . && uv run ruff check .
```

```bash
uv run alzkit validate --strict
```

```bash
uv run alzkit docs check
```

```bash
uv run pytest
```

```bash
uv run alzkit terraform check
```

CI（`.github/workflows/ci.yaml`）は、同じコマンドに加えてワークフロー自体の検査（actionlint、zizmor）を実行する。

Azure に接続するもの:

```bash
uv run alzkit seed plan
```

```bash
uv run pytest tests/plan --plan-json tfplan.json --stack bootstrap
```

```bash
uv run pytest tests/spec --live
```

- `validate --strict` は、仮の値（`00000000-...` の ID、`example.invalid` のアドレス）が残っていると失敗する。
- `seed plan` は、初期構築（種まき）で作成・変更するものを、読み取りだけで表示する。
- `tests/plan` は、`terraform show -json` の出力を検査する。パイプラインが plan のたびに実行する。
- `tests/spec --live` は、設定したテナントに読み取りで接続する。`--live` を付けなければ接続しない。
  基盤を削除した後の検査（`test_destroyed.py`）は、`--after-destroy` を付けたときだけ実行する。
