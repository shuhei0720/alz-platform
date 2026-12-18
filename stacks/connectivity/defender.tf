# Defender for Cloud の設定（プランと通知先）。接続用サブスクリプションに設定する。

module "defender" {
  source          = "../../modules/defender"
  config_dir      = "${path.root}/../../config"
  subscription_id = local.subscription_id
  retry_errors    = local.retry_not_ready

  depends_on = [azapi_resource_action.provider]
}
