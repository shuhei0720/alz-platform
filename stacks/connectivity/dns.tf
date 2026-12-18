# Private Link 用の Private DNS ゾーン。1 組だけ作り、全リージョンで共有する。
#
# - corp に作った Private Endpoint のレコードは、ポリシー（Deploy-Private-DNS-Zones）がここに登録する。
#   ゾーンの一覧は、そのポリシーが登録先にするものと同じにする（実環境テストが、一致を確かめる）。
# - スポークからの名前解決は、払い出しがゾーンをスポークの VNet にリンクして行う。
#   ファイアウォールの DNS プロキシを使う構成（production）は、まだ作っていない。

locals {
  # ゾーンの一覧は modules/config にある（払い出しのスタックも、同じ一覧でスポークにリンクする）。
  zones = toset(module.config.private_dns_zone_names)
}

resource "azapi_resource" "dns_group" {
  type      = "Microsoft.Resources/resourceGroups@2025-04-01"
  parent_id = local.subscription_id
  name      = local.resources.dns_resource_group_name
  location  = local.location
  tags      = local.tags

  depends_on = [azapi_resource_action.provider]
}

resource "azapi_resource" "zone" {
  for_each = local.zones

  type      = "Microsoft.Network/privateDnsZones@2024-06-01"
  parent_id = azapi_resource.dns_group.id
  name      = each.key
  location  = "global"
  tags      = local.tags

  # 作った直後のゾーンは、読み取りが「見つからない」になることがある。待ってやり直す。
  # やり直さないと、ゾーンはあるのに state に入らず、次の apply が「すでにある」で止まる。
  retry = { error_message_regex = concat(local.retry_not_ready, ["ResourceNotFound"]) }
}
