# ハブのサブネットを、ガードレールの「経路表のないサブネットを拒否する」から外す（本番の階層だけ）。
#
# ファイアウォールがある構成では、Enforce-GR-Network0 が、経路表のないサブネットの作成を拒否する
# （settings.tf の subnetUdr）。ハブのサブネットは、Azure のサービス（ファイアウォール、ゲートウェイ、
# DNS Private Resolver）のためのもので、経路はサービスと基盤が決める（GatewaySubnet には、基盤が経路表を付ける）。
# 経路表を付けると、かえって動かなくなるものがある（AzureFirewallManagementSubnet など）。
# 範囲は、ハブを置くリソースグループだけ。このスタックより先に、接続のスタックが作っている。

locals {
  hub_exemptions = var.hierarchy == "root" && local.toggles.firewall ? {
    for region, network in local.resources.network_regions : region => network.resource_group_id
  } : {}
}

resource "azapi_resource" "hub_exemption" {
  for_each = local.hub_exemptions

  type      = "Microsoft.Authorization/policyExemptions@2026-01-01-preview"
  parent_id = each.value
  name      = "hub-subnets-without-route-table"

  body = {
    properties = {
      policyAssignmentId           = azapi_resource.assignment["${local.hierarchy.groups["platform"].id}/Enforce-GR-Network0"].id
      exemptionCategory            = "Mitigated"
      displayName                  = "ハブのサブネットの経路表（${each.key}）"
      description                  = "ハブのサブネットは Azure のサービスのためのもの。経路はサービスと基盤が決める（GatewaySubnet には基盤が経路表を付ける）。"
      policyDefinitionReferenceIds = ["Deny-Subnet-Without-Udr"]
    }
  }

  response_export_values = []
  retry = merge(local.retry, {
    error_message_regex = concat(local.retry.error_message_regex, ["PolicyAssignmentNotFound"])
  })
}
