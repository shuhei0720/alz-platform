# 不変ストレージへのログの書き出し先（ADR-0042）。管理用サブスクリプションに置く。
#
# 書き出したログは、保持の期間が過ぎるまで、だれにも消せない。そのため、基盤を削除しても、
# このスタックは削除しない（config/stacks.yaml の kept）。基盤を作り直しても、同じ書き出し先を使い続ける。
#
# 先にリソースグループだけを作る。ポリシーのスタックが、ここに適用除外を置く
# （modules/policy/log-storage-exemption.tf）。ストレージは、適用除外が入ってから足す（ADR-0042 の「入れる順番」）。

module "config" {
  source     = "../../modules/config"
  config_dir = "${path.root}/../../config"
}

locals {
  location  = module.config.primary_region
  tags      = module.config.tags
  resources = module.config.platform_resources

  subscription_id = "/subscriptions/${module.config.subscriptions.management}"
}

resource "azapi_resource" "archive_group" {
  type      = "Microsoft.Resources/resourceGroups@2025-04-01"
  parent_id = local.subscription_id
  name      = local.resources.log_archive_resource_group_name
  location  = local.location
  tags      = local.tags

  body = {}

  response_export_values = []
}
