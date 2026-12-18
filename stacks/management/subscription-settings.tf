# サブスクリプションごとの共通の設定（Defender for Cloud、アクティビティログの送信、サービス正常性の通知）。
# 管理用とセキュリティ用のサブスクリプションに設定する。
#
# 設定は、そのサブスクリプションを受け持つスタックが行う。接続用は connectivity スタック、
# 払い出したサブスクリプションは landing-zones スタック。

locals {
  subscriptions = {
    for name in ["management", "security"] : name => "/subscriptions/${module.config.subscriptions[name]}"
  }
}

# セキュリティ用サブスクリプションには、このスタックはほかにリソースを置かない。
# 共通の設定に要る登録だけを行う（管理用は、main.tf でまとめて登録する）。
resource "azapi_resource_action" "security_provider" {
  for_each = toset(["Microsoft.Insights", "Microsoft.Security"])

  type        = "Microsoft.Resources/subscriptions@2021-04-01"
  resource_id = local.subscriptions["security"]
  action      = "providers/${each.key}/register"
  method      = "POST"
}

module "subscription_settings" {
  for_each = local.subscriptions

  source          = "../../modules/subscription-settings"
  config_dir      = "${path.root}/../../config"
  subscription_id = each.value
  retry_errors    = local.retry_not_ready

  # アクティビティログの送り先は、このスタックが作るワークスペース。
  depends_on = [
    azapi_resource_action.provider,
    azapi_resource_action.security_provider,
    azapi_resource.workspace,
  ]
}
