variable "config_dir" {
  description = "基盤設定（platform.yaml など）を置いたディレクトリ。"
  type        = string
}

variable "subscription_id" {
  description = "設定するサブスクリプションのリソース ID（/subscriptions/<ID>）。"
  type        = string
}

variable "defender_plans" {
  description = "有効にする Defender for Cloud のプラン（設定での名前）。null なら、全体の既定（プロファイルの defender_plans）。"
  type        = list(string)
  default     = null
}

variable "extra_emails" {
  description = "基盤の担当のほかに、通知を受け取るメールアドレス（払い出しの責任者）。"
  type        = list(string)
  default     = []
}

variable "retry_errors" {
  description = "待ってやり直すエラー（登録したばかりのリソースプロバイダーが、まだ反映されていないときなど）。"
  type        = list(string)
}
