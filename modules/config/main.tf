# 基盤設定を読み、切り替え項目を解決する。全スタックがこのモジュールを通して設定を読む。
#
# 解決の規則（Python の alzkit.config と同じ。tests/unit/test_terraform_parity.py が一致を確認する）:
#   1. 全体の値       = プロファイルの既定値 に toggle_overrides を上書き
#   2. リージョンの値 = 全体の値のうちリージョン単位の項目 に、そのリージョンの toggle_overrides を上書き

locals {
  profiles_dir = coalesce(var.profiles_dir, "${var.config_dir}/profiles")
  schemas_dir  = coalesce(var.schemas_dir, "${path.module}/../../schemas")

  platform = yamldecode(file("${var.config_dir}/platform.yaml"))
  profile  = yamldecode(file("${local.profiles_dir}/${local.platform.profile}.yaml"))

  # リージョン単位で上書きできる項目は、スキーマの定義から読む。
  toggles_schema = jsondecode(file("${local.schemas_dir}/toggles.schema.json"))
  regional_keys  = keys(local.toggles_schema["$defs"]["regional_partial"]["properties"])

  toggles = merge(local.profile.toggles, try(local.platform.toggle_overrides, {}))

  regions = {
    for name, region in local.platform.regions : name => {
      role       = region.role
      short_name = region.short_name
      toggles = merge(
        { for key in local.regional_keys : key => local.toggles[key] },
        try(region.toggle_overrides, {}),
      )
    }
  }

  primary_regions = [for name, region in local.regions : name if region.role == "primary"]
}

# 命名規則。スタック間の値の受け渡しは、ここで組み立てた名前と ID で行う。
# Python の alzkit.naming と同じ規則（tests/unit/test_terraform_parity.py が一致を確認する）。
locals {
  root_id       = local.platform.root_id
  primary_short = local.regions[one(local.primary_regions)].short_name

  control_plane_subscription_id = local.platform.control_plane.subscription_id
  control_plane_resource_group  = "rg-${local.root_id}-control-${local.primary_short}"
  control_plane_resource_group_id = join("/", [
    "/subscriptions", local.control_plane_subscription_id,
    "resourceGroups", local.control_plane_resource_group,
  ])

  # ストレージアカウント名は全世界で一意にする必要がある。サブスクリプション ID から決める。
  state_storage_account = "st${local.root_id}tf${substr(sha256(local.control_plane_subscription_id), 0, 8)}"

  github = local.platform.github
}

# ポリシーのマネージド ID に割り当ててよいロール（config/policy-roles.yaml）。
locals {
  policy_roles_path = "${var.config_dir}/policy-roles.yaml"
  policy_role_ids = (
    fileexists(local.policy_roles_path)
    ? [for role in yamldecode(file(local.policy_roles_path)).roles : role.id]
    : []
  )
}

# ポリシーの設定（config/policy.yaml）。
locals {
  policy_gates = try(yamldecode(file("${var.config_dir}/policy.yaml")).gated_assignments, [])
  # 切り替え項目が無効なので、割り当てないポリシー。
  # equals があれば、項目がその値のときだけ割り当てる。なければ、項目が true のときに割り当てる。
  excluded_policy_assignments = sort(distinct(flatten([
    for gate in local.policy_gates : gate.assignments
    if tostring(local.toggles[gate.toggle]) != tostring(try(gate.equals, true))
  ])))
}

# スタックの一覧（config/stacks.yaml）。
locals {
  stacks_path = "${var.config_dir}/stacks.yaml"
  # ファイルがなければ、スタックはない。
  stacks_raw = try(yamldecode(file(local.stacks_path)).stacks, [])
  stacks = [
    for stack in local.stacks_raw : {
      name           = stack.name
      identity       = stack.identity
      layer          = stack.layer
      resource_types = stack.resource_types
      # このスタックが、デプロイ先のサブスクリプションに登録するリソースプロバイダー。
      resource_providers = try(stack.resource_providers, [])
    }
  ]
}

# ログの保存先の設定（config/logging.yaml）。
locals {
  logging_path = "${var.config_dir}/logging.yaml"
  logging_raw  = try(yamldecode(file(local.logging_path)), null)
  logging = local.logging_raw == null ? null : {
    retention_days          = local.logging_raw.workspace.retention_days
    daily_cap_gb            = local.logging_raw.workspace.daily_cap_gb
    daily_cap_alert_percent = local.logging_raw.workspace.daily_cap_alert_percent
    # 通知するしきい値（GB）。
    daily_cap_alert_gb  = local.logging_raw.workspace.daily_cap_gb * local.logging_raw.workspace.daily_cap_alert_percent / 100
    long_term_retention = local.logging_raw.long_term_retention
  }
}

# 管理グループの階層（config/management-groups.yaml）。
# 本番の階層（root）と検証用の階層（canary）は、同じ構成になる。
# Python の alzkit.config・alzkit.naming と同じ規則（tests/unit/test_terraform_parity.py が一致を確認する）。
locals {
  hierarchy_path = "${var.config_dir}/management-groups.yaml"
  # ファイルがなければ、最上位の下には何も作らない。
  hierarchy_groups = try(yamldecode(file(local.hierarchy_path)).management_groups, [])

  # 最上位からの深さ。Terraform は、深さごとにリソースを分けて順に作る。
  group_parents  = { for group in local.hierarchy_groups : group.name => try(group.parent, null) }
  groups_level_1 = [for name, parent in local.group_parents : name if parent == null]
  groups_level_2 = [for name, parent in local.group_parents : name if contains(local.groups_level_1, coalesce(parent, "-"))]
  groups_level_3 = [for name, parent in local.group_parents : name if contains(local.groups_level_2, coalesce(parent, "-"))]
  group_levels = merge(
    { for name in local.groups_level_1 : name => 1 },
    { for name in local.groups_level_2 : name => 2 },
    { for name in local.groups_level_3 : name => 3 },
  )

  top_ids = {
    root   = local.root_id
    canary = "${local.root_id}-canary"
  }

  hierarchies = {
    for key, top_id in local.top_ids : key => {
      top_id            = top_id
      top_resource_id   = "/providers/Microsoft.Management/managementGroups/${top_id}"
      architecture_name = "${top_id}-hierarchy"
      groups = {
        for group in local.hierarchy_groups : group.name => {
          id           = "${top_id}-${group.name}"
          resource_id  = "/providers/Microsoft.Management/managementGroups/${top_id}-${group.name}"
          display_name = key == "root" ? group.display_name : "${group.display_name} (canary)"
          parent_id    = try(group.parent, null) == null ? top_id : "${top_id}-${group.parent}"
          level        = local.group_levels[group.name]
          # 基盤用サブスクリプションを置くのは、本番の階層だけ。
          subscriptions = {
            for name in(key == "root" ? try(group.subscriptions, []) : []) :
            name => local.platform.subscriptions[name]
          }
        }
      }
    }
  }
}

# 基盤のリソースの名前と ID。作るスタックと、それを参照するスタック（ポリシーなど）が、同じ値を使う。
# Python の alzkit.naming.platform_resources と同じ規則（tests/unit/test_terraform_parity.py が一致を確認する）。
locals {
  management_subscription   = "/subscriptions/${local.platform.subscriptions.management}"
  connectivity_subscription = "/subscriptions/${local.platform.subscriptions.connectivity}"

  logs_resource_group    = "rg-${local.root_id}-logs-${local.primary_short}"
  logs_resource_group_id = "${local.management_subscription}/resourceGroups/${local.logs_resource_group}"
  dns_resource_group     = "rg-${local.root_id}-dns-${local.primary_short}"
  network_resource_group = "rg-${local.root_id}-network-${local.primary_short}"

  platform_resources = {
    # ログ基盤（管理用サブスクリプション）
    logs_resource_group_name     = local.logs_resource_group
    logs_resource_group_id       = local.logs_resource_group_id
    log_analytics_workspace_name = "law-${local.root_id}-${local.primary_short}"
    log_analytics_workspace_id   = "${local.logs_resource_group_id}/providers/Microsoft.OperationalInsights/workspaces/law-${local.root_id}-${local.primary_short}"
    # Azure Monitor エージェント用の ID と、データ収集ルール
    monitor_agent_identity_name = "id-${local.root_id}-ama-${local.primary_short}"
    monitor_agent_identity_id   = "${local.logs_resource_group_id}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-${local.root_id}-ama-${local.primary_short}"
    data_collection_rule_ids = {
      for name in ["vminsights", "changetracking", "defendersql"] :
      name => "${local.logs_resource_group_id}/providers/Microsoft.Insights/dataCollectionRules/dcr-${local.root_id}-${name}-${local.primary_short}"
    }
    # 基盤管理者への通知先と、ログの取り込み量の通知
    platform_action_group_name = "ag-${local.root_id}-platform"
    platform_action_group_id   = "${local.logs_resource_group_id}/providers/Microsoft.Insights/actionGroups/ag-${local.root_id}-platform"
    log_cap_alert_name         = "alert-${local.root_id}-log-daily-cap"
    log_cap_alert_id           = "${local.logs_resource_group_id}/providers/Microsoft.Insights/scheduledQueryRules/alert-${local.root_id}-log-daily-cap"
    # 基盤用サブスクリプションの予算
    budget_ids = {
      for name, subscription_id in local.platform.subscriptions :
      name => "/subscriptions/${subscription_id}/providers/Microsoft.Consumption/budgets/budget-${local.root_id}-${name}"
    }
    # Private DNS ゾーン（接続用サブスクリプション）
    dns_resource_group_name = local.dns_resource_group
    dns_resource_group_id   = "${local.connectivity_subscription}/resourceGroups/${local.dns_resource_group}"
    # DDoS ネットワーク保護プラン（ddos_protection が network のときだけ作る）
    ddos_protection_plan_id = "${local.connectivity_subscription}/resourceGroups/${local.network_resource_group}/providers/Microsoft.Network/ddosProtectionPlans/ddos-${local.root_id}-${local.primary_short}"
    # ポリシーが、各サブスクリプションに作るリソースグループ
    defender_export_resource_group_name = "rg-${local.root_id}-defender-export"
    service_health_resource_group_name  = "rg-${local.root_id}-service-health"
  }
}
