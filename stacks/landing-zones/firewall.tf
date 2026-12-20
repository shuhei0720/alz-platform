# 払い出しの VNet を、ハブのファイアウォールに通すための部品（ファイアウォールがあるとき。docs/design/DES-006 7 章）。
#
# - 経路表: 払い出しのサブネットに付ける（どの払い出しでも）。ファイアウォールがある構成では、ガードレールが、
#   経路表のないサブネットの作成を拒否する。経路は、AVNM のルーティング構成が書き足す（corp だけ）
# - DNS: corp の VNet の DNS を、そのリージョンのファイアウォールの DNS プロキシに向ける。ファイアウォールがないときと、
#   AI ワークロード用の VNet は、Azure の既定に戻す（DNS は基盤が持つ。利用者は変えない。docs/adr/ADR-0045）
# - GatewaySubnet の経路: ゲートウェイがあるとき、オンプレミスから corp の VNet への通信を、ファイアウォールに通す
# - ルール: 定義の firewall_rules を、そのリージョンのファイアウォールのポリシーに、払い出しごとのルールのまとまりとして入れる。
#   送信元（outbound）と宛先（inbound）は、この払い出しの VNet の範囲を入れた IP グループ。
#   AI ワークロード用の VNet には、エージェントが Entra ID にサインインする通信のルールを足す
#
# 接続用サブスクリプションに作るもの（GatewaySubnet の経路、IP グループ、ルールのまとまり）は、vending の ID の
# 接続用サブスクリプションのロール（bootstrap の vending_network）で作る。

locals {
  corp    = try(local.definition.management_group, null) == "corp"
  gateway = local.toggles.expressroute_gateway || local.toggles.vpn_gateway

  routed_networks   = local.toggles.firewall ? local.networks : {}
  firewall_networks = local.toggles.firewall && local.corp ? local.networks : {}

  firewall_rules = try(local.definition.firewall_rules, [])
  # AI ワークロード用の VNet に足すルール（modules/config の ai_network。{region} を、そのリージョンの名前にする）。
  ai_firewall_rules = {
    for region in keys(local.firewall_networks) : region => [
      for rule in module.config.ai_network.firewall_rules : merge(
        rule, can(rule.fqdns) ? { fqdns = [for fqdn in rule.fqdns : replace(fqdn, "{region}", region)] } : {}
      )
    ] if local.networks[region].ai
  }
  region_rules = {
    for region in keys(local.firewall_networks) : region => concat(local.firewall_rules, try(local.ai_firewall_rules[region], []))
  }
  ruled_networks = { for region, network in local.firewall_networks : region => network if length(local.region_rules[region]) > 0 }

  # ファイアウォールのプライベート IP。ファイアウォールは読まず、ハブの範囲から、接続のスタックと同じ式で出す
  # （ファイアウォールを足す変更の plan では、まだファイアウォールがない。ハブの VNet は、どのプロファイルにもある）。
  # 接続のスタックが、作ったファイアウォールの IP がこれと同じことを確かめる。
  firewall_subnet = module.config.hub_network.subnet_layout.AzureFirewallSubnet
  firewall_ip = {
    for region, hub in data.azapi_resource.hub :
    region => cidrhost(
      cidrsubnet(hub.output.properties.addressSpace.addressPrefixes[0], local.firewall_subnet.newbits, local.firewall_subnet.index),
      module.config.hub_network.firewall_host,
    )
  }
  network_prefix = {
    for region in keys(local.networks) : region => azapi_resource.network[region].output.properties.addressSpace.addressPrefixes[0]
  }

  # ファイアウォールのポリシーとルールのまとまりは、同時に 1 つしか変えられない（ほかの払い出しと、接続のスタック）。
  retry_policy_busy = ["FirewallPolicyUpdateNotAllowed", "FirewallPolicyRuleCollectionGroupUpdateNotAllowed", "AnotherOperationInProgress"]
}

data "azapi_resource" "hub" {
  for_each = local.firewall_networks

  type                   = "Microsoft.Network/virtualNetworks@2026-03-01"
  resource_id            = local.resources.network_regions[each.key].hub_virtual_network_id
  response_export_values = ["properties.addressSpace.addressPrefixes"]
}

# --- 経路表 -----------------------------------------------------------------------

resource "azapi_resource" "route_table" {
  for_each = local.routed_networks

  type      = "Microsoft.Network/routeTables@2026-03-01"
  parent_id = azapi_resource.network_group[each.key].id
  name      = "rt-${var.name}-${each.value.short}"
  location  = each.key
  tags      = local.tags

  body = {
    properties = {
      # ゲートウェイが学んだ経路は伝えない。オンプレミスへの通信も、ファイアウォールを通す。
      disableBgpRoutePropagation = true
    }
  }

  # 経路は、AVNM が書き足す。利用者が足してもよい（宛先が 0.0.0.0/0 の経路は書かない。DES-006）。
  # ここで本体を書き直すと、経路が消える。
  lifecycle {
    ignore_changes = [body, tags]
  }
}

# --- DNS --------------------------------------------------------------------------

resource "azapi_update_resource" "dns_servers" {
  for_each = local.corp ? local.networks : {}

  type        = "Microsoft.Network/virtualNetworks@2026-03-01"
  resource_id = azapi_resource.network[each.key].id

  body = {
    properties = {
      dhcpOptions = {
        # 空にすると、Azure の既定の DNS に戻る（Azure は、空の一覧をそのまま返す。実環境で確認）。
        dnsServers = local.toggles.firewall && !each.value.ai ? [local.firewall_ip[each.key]] : []
      }
    }
  }

  # この更新は、いまの VNet を読んで書き戻す（PUT）。読み取り専用の割り当て済みの範囲
  # （allocatedAddressPrefixes）は書き戻されず、範囲（addressPrefixes）だけが残るので、
  # 「範囲は IPAM の割り当てから」のポリシー（Deny-VNet-Without-Ipam）に拒否される。
  # 作るときと同じく範囲を空で送ると、Azure は IPAM の割り当てから範囲を保つ（実環境で確認）。
  # sensitive_body は送るだけで読み戻さないので、毎回の差分にもならない。
  sensitive_body = {
    properties = {
      addressSpace = { addressPrefixes = [] }
    }
  }

  # 同じ VNet への変更は、同時に 1 つだけ。
  locks = [azapi_resource.network[each.key].id]
  retry = { error_message_regex = ["AnotherOperationInProgress"] }

  depends_on = [azapi_resource.subnet]
}

# --- GatewaySubnet の経路 ---------------------------------------------------------

resource "azapi_resource" "gateway_route" {
  for_each = local.gateway ? local.firewall_networks : {}

  type      = "Microsoft.Network/routeTables/routes@2026-03-01"
  parent_id = local.resources.network_regions[each.key].gateway_route_table_id
  name      = "${var.name}-${each.value.short}"

  body = {
    properties = {
      addressPrefix    = local.network_prefix[each.key]
      nextHopType      = "VirtualAppliance"
      nextHopIpAddress = local.firewall_ip[each.key]
    }
  }

  # ほかの払い出しも、同じ経路表に経路を足す。
  retry = { error_message_regex = ["AnotherOperationInProgress", "RetryableError"] }
}

# --- ファイアウォールのルール -----------------------------------------------------

# この払い出しの VNet の範囲。ルールの送信元（outbound）と宛先（inbound）に使う。
resource "azapi_resource" "ip_group" {
  for_each = local.ruled_networks

  type      = "Microsoft.Network/ipGroups@2026-03-01"
  parent_id = local.resources.network_regions[each.key].resource_group_id
  name      = "ipg-${var.name}-${each.value.short}"
  location  = each.key
  tags      = merge(local.tags, { landing_zone = var.name })

  body = {
    properties = {
      ipAddresses = [local.network_prefix[each.key]]
    }
  }

  # IP グループを変えると、参照しているポリシーも更新される。その間は変えられない。
  retry = { error_message_regex = local.retry_policy_busy }
}

module "firewall_rules" {
  source   = "../../modules/firewall-rules"
  for_each = local.ruled_networks

  rules               = local.region_rules[each.key]
  sources             = { ip_groups = [azapi_resource.ip_group[each.key].id] }
  inbound_destination = azapi_resource.ip_group[each.key].id
}

resource "azapi_resource" "firewall_rules" {
  for_each = local.ruled_networks

  type      = "Microsoft.Network/firewallPolicies/ruleCollectionGroups@2026-03-01"
  parent_id = local.resources.network_regions[each.key].firewall_policy_id
  # 共通ルール（rcg-<root_id>-common）と重ならないよう、lz- を付ける。
  name = "rcg-lz-${var.name}"

  body = {
    properties = {
      # 共通ルール（200）の後。どれも許可のルールなので、順番で結果は変わらない。払い出しどうしは同じ優先度でよい。
      priority        = 20000
      ruleCollections = module.firewall_rules[each.key].rule_collections
    }
  }

  retry = { error_message_regex = local.retry_policy_busy }

  timeouts {
    create = "60m"
    update = "60m"
    delete = "60m"
  }
}
