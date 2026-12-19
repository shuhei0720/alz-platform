# 払い出す VNet。リージョンごとに 1 つ。
#
# - アドレスは、払い出し用のプール（AVNM の IPAM）から、大きさを指定して割り当てる
# - corp と online の VNet は、それぞれのネットワークグループに入れる。
#   corp は AVNM がハブにつなぐ。組織共通の拒否ルールは、どちらにも掛かる
# - ファイアウォールの DNS プロキシがない構成では、corp の VNet を Private DNS ゾーンに直接リンクする
# - ファイアウォールがある構成の部品（経路表、DNS、GatewaySubnet の経路、ルール）は firewall.tf
#
# VNet の中（サブネットの追加など）は、利用者が自分で変えてよい。作ったあとの VNet 本体は、差分の対象にしない。

locals {
  networks = {
    for region, network in try(local.definition.networks, {}) : region => {
      short   = module.config.regions[region].short_name
      size    = network.size
      subnets = try(network.subnets, [])
      pool_id = local.resources.network_regions[region].ipam_pools.landingzones.id
      # sandbox は、どのグループにも入れない。
      group_id = try(local.resources.network_regions[region].network_group_ids[local.definition.management_group], null)
    }
  }

  # 基盤が作るサブネット。アドレスは、VNet に割り当てられた範囲を、上から順に切り出す。
  subnets = merge([
    for region, network in local.networks : {
      for index, subnet in network.subnets : "${region}/${subnet.name}" => {
        region = region
        name   = subnet.name
        prefix = cidrsubnets(
          azapi_resource.network[region].output.properties.addressSpace.addressPrefixes[0],
          [for item in network.subnets : item.size - network.size]...
        )[index]
      }
    }
  ]...)

  # ファイアウォールがないとき、corp のスポークは、ゾーンに直接リンクして名前を解決する。
  # ゾーンにない名前は、インターネットの DNS に問い合わせる（フォールバック）。
  link_zones = try(local.definition.management_group, null) == "corp" && !local.toggles.firewall
  dns_links = merge([
    for region, network in local.networks : {
      for zone in module.config.private_dns_zone_names : "${region}/${zone}" => {
        region = region
        zone   = zone
      }
    } if local.link_zones
  ]...)
}

resource "azapi_resource" "network_group" {
  for_each = local.networks

  type      = "Microsoft.Resources/resourceGroups@2025-04-01"
  parent_id = local.subscription
  name      = "rg-${var.name}-network-${each.value.short}"
  location  = each.key
  tags      = local.tags

  retry = { error_message_regex = local.retry_not_ready }

  depends_on = [azapi_resource_action.provider]
}

resource "azapi_resource" "network" {
  for_each = local.networks

  type      = "Microsoft.Network/virtualNetworks@2026-03-01"
  parent_id = azapi_resource.network_group[each.key].id
  name      = "vnet-${var.name}-${each.value.short}"
  location  = each.key
  tags      = local.tags

  body = {
    properties = {
      addressSpace = {
        ipamPoolPrefixAllocations = [{
          numberOfIpAddresses = tostring(pow(2, 32 - each.value.size))
          pool                = { id = each.value.pool_id }
        }]
      }
    }
  }

  response_export_values = ["properties.addressSpace.addressPrefixes"]

  retry = { error_message_regex = local.retry_not_ready }

  # 作ったあとは、利用者が変えてよい（サブネット、DNS など）。大きさは、払い出した後は変えられない。
  lifecycle {
    ignore_changes = [body, tags]
  }
}

# 基盤が作るサブネットに付ける、空のネットワークセキュリティグループ。ルールは利用者が足す。
resource "azapi_resource" "security_group" {
  for_each = { for region, network in local.networks : region => network if length(network.subnets) > 0 }

  type      = "Microsoft.Network/networkSecurityGroups@2026-03-01"
  parent_id = azapi_resource.network_group[each.key].id
  name      = "nsg-${var.name}-${each.value.short}"
  location  = each.key
  tags      = local.tags

  body = {}

  lifecycle {
    ignore_changes = [body, tags]
  }
}

resource "azapi_resource" "subnet" {
  for_each = local.subnets

  type      = "Microsoft.Network/virtualNetworks/subnets@2026-03-01"
  parent_id = azapi_resource.network[each.value.region].id
  name      = each.value.name

  body = {
    properties = merge(
      {
        addressPrefix = each.value.prefix
        # 既定の送信アクセス（暗黙の送信元 IP）を使わない。
        defaultOutboundAccess = false
        networkSecurityGroup  = { id = azapi_resource.security_group[each.value.region].id }
      },
      # ファイアウォールがある構成では、経路表を付ける（firewall.tf）。
      local.toggles.firewall ? { routeTable = { id = azapi_resource.route_table[each.value.region].id } } : {},
    )
  }

  # 同じ VNet への変更は、同時に 1 つだけ。
  locks = [azapi_resource.network[each.value.region].id]

  # 作ったあとは、利用者が変えてよい（委任、サービスエンドポイントなど）。
  lifecycle {
    ignore_changes = [body]
  }
}

# ネットワークグループに入れる。入れると、AVNM が 1〜2 分でハブとのピアリングを張る（corp）。
resource "azapi_resource" "member" {
  for_each = { for region, network in local.networks : region => network if network.group_id != null }

  type      = "Microsoft.Network/networkManagers/networkGroups/staticMembers@2026-03-01"
  parent_id = each.value.group_id
  name      = "${var.name}-${each.value.short}"

  body = {
    properties = {
      resourceId = azapi_resource.network[each.key].id
    }
  }

  # VNet の中を作り終えてから入れる。サブネットの作成と同時に入れると、AVNM が VNet を変更できず、
  # 所属が失敗の状態になる（実環境で確認）。
  depends_on = [azapi_resource.subnet, azapi_resource.dns_link, azapi_update_resource.dns_servers]
}

resource "azapi_resource" "dns_link" {
  for_each = local.dns_links

  type      = "Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01"
  parent_id = "${local.resources.dns_resource_group_id}/providers/Microsoft.Network/privateDnsZones/${each.value.zone}"
  name      = "${var.name}-${local.networks[each.value.region].short}"
  location  = "global"
  tags      = local.tags

  body = {
    properties = {
      registrationEnabled = false
      resolutionPolicy    = "NxDomainRedirect"
      virtualNetwork      = { id = azapi_resource.network[each.value.region].id }
    }
  }
}
