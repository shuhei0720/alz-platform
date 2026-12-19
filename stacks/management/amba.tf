# AMBA（Azure Monitor Baseline Alerts。切り替え項目 amba）のうち、このスタックが持つもの。ADR-0044。
#
# - 有効なとき: ログ検索のアラートが使う ID
# - 無効なとき: AMBA のポリシーが作ったアラートのルールの片付け

# AMBA のログ検索のアラート（仮想マシンの死活、ディスクの空きなど）が、ワークスペースを読むのに使う ID。
# 最上位の管理グループでの「監視閲覧者」は、ポリシーのスタックが割り当てる
# （modules/policy/amba.tf。この ID は、ロールを割り当てられない）。
resource "azapi_resource" "amba_identity" {
  count = local.toggles.amba ? 1 : 0

  type      = "Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30"
  parent_id = azapi_resource.logs_group.id
  name      = local.resources.amba_identity_name
  location  = local.location
  tags      = local.tags

  body = {}

  retry = {
    error_message_regex = local.retry_not_ready
  }

  depends_on = [azapi_resource_action.provider]
}

# AMBA のルールのうち、リソースごとのメトリックのルールなどは、対象のリソースのリソースグループに置かれる。
# 割り当てを外しても消えず、費用がかかり続ける。無効なとき、本番の階層のすべてのサブスクリプションから、
# AMBA のタグ（_deployed_by_amba）の付いたルールを探して消す。消すものは plan に出る。
#
# - 各サブスクリプションの AMBA の置き場所（rg-<root_id>-amba-<短縮名>）の中は、ここでは消さない。
#   そのサブスクリプションのスタックが、リソースグループごと消す
# - 無効にした直後は、まだ割り当てがある（ポリシーのスタックは、このスタックの後）。その間に作られた
#   ルールは、次の実行（毎日の差分検知を含む）で消える
# - 1 回に消すのは 1000 件まで。残りは、次の実行で消える
# - 消す権限は、このスタックの ID の、最上位の管理グループでの監視の共同作成者（stacks/bootstrap/roles.tf）
# - 基盤の削除のときは、パイプラインが、このスタックを消す前に同じものを消す（alzkit amba cleanup）
locals {
  amba_rule_types = {
    "microsoft.insights/metricalerts"        = "Microsoft.Insights/metricAlerts@2026-01-01"
    "microsoft.insights/scheduledqueryrules" = "Microsoft.Insights/scheduledQueryRules@2026-03-01"
    "microsoft.insights/activitylogalerts"   = "Microsoft.Insights/activityLogAlerts@2026-01-01"
  }
  amba_leftovers = local.toggles.amba ? {} : {
    for row in data.azapi_resource_action.amba_leftovers[0].output.rules : row.id => local.amba_rule_types[row.type]
  }
}

data "azapi_resource_action" "amba_leftovers" {
  count = local.toggles.amba ? 0 : 1

  type        = "Microsoft.ResourceGraph@2024-04-01"
  resource_id = "/providers/Microsoft.ResourceGraph"
  action      = "resources"
  method      = "POST"
  body = {
    query = join(" ", [
      "resources",
      "| where type in~ (${join(", ", [for type in keys(local.amba_rule_types) : "'${type}'"])})",
      "| where isnotempty(tags['_deployed_by_amba'])",
      "| where resourceGroup !~ '${local.resources.subscription_settings.amba_resource_group_name}'",
      "| project id, type = tolower(type)",
      "| order by id asc",
    ])
    managementGroups = [module.config.root_id]
    options          = { resultFormat = "objectArray", "$top" = 1000 }
  }

  response_export_values = { rules = "data" }
}

resource "azapi_resource_action" "amba_leftover" {
  for_each = local.amba_leftovers

  type        = each.value
  resource_id = each.key
  method      = "DELETE"

  retry = {
    error_message_regex = local.retry_not_ready
  }
}
