# Defender for Cloud の設定（プランと通知先）。管理用とセキュリティ用のサブスクリプションに設定する。
#
# 設定は、そのサブスクリプションを受け持つスタックが行う。接続用は connectivity スタック、
# 払い出したサブスクリプションは landing-zones スタック。

locals {
  defender_subscriptions = {
    for name in ["management", "security"] : name => "/subscriptions/${module.config.subscriptions[name]}"
  }
}

# セキュリティ用サブスクリプションには、このスタックはほかにリソースを置かない。
# Defender の設定に要る登録だけを行う（管理用は、main.tf でまとめて登録する）。
resource "azapi_resource_action" "security_provider" {
  type        = "Microsoft.Resources/subscriptions@2021-04-01"
  resource_id = local.defender_subscriptions["security"]
  action      = "providers/Microsoft.Security/register"
  method      = "POST"
}

module "defender" {
  for_each = local.defender_subscriptions

  source          = "../../modules/defender"
  config_dir      = "${path.root}/../../config"
  subscription_id = each.value
  retry_errors    = local.retry_not_ready

  depends_on = [azapi_resource_action.provider, azapi_resource_action.security_provider]
}
