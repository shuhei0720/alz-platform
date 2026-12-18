# サブスクリプションごとに 1 つずつ置く、共通の設定。サブスクリプション 1 つ分。
#
# - Defender for Cloud の、脅威を検知するプラン（有料）と通知先（defender.tf）
#
# 設定するのは、そのサブスクリプションを受け持つスタック（management、connectivity、landing-zones）。
# ポリシーの修復には任せない。何を設定するかが plan に出て、削除のときに元へ戻せる
# （docs/adr/ADR-0016-defender-for-cloud.md）。

module "config" {
  source     = "../config"
  config_dir = var.config_dir
}
