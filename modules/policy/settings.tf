# ALZ ライブラリの割り当てに、この基盤の値を入れる。

locals {
  resources = module.config.platform_resources
  toggles   = module.config.toggles
  contacts  = module.config.contacts

  # このスタックより先にできているリソースグループ。修復用の ID に、この中のリソースを対象にした
  # ロールを割り当てる。config/stacks.yaml で、ポリシーより上にあるスタックが作るものだけを書く。
  resource_groups_ready = [
    local.resources.logs_resource_group_id, # management
    local.resources.dns_resource_group_id,  # connectivity
  ]

  # ライブラリが「既定値」として受け取る値。参照先のリソースの ID は命名規則から組み立てるので、
  # リソースがまだなくても決まる（参照先のスタックが、同じ名前で作る）。
  default_values = {
    # ログの保存先と、仮想マシンの監視
    log_analytics_workspace_id                  = local.resources.log_analytics_workspace_id
    ama_user_assigned_managed_identity_id       = local.resources.monitor_agent_identity_id
    ama_user_assigned_managed_identity_name     = local.resources.monitor_agent_identity_name
    ama_vm_insights_data_collection_rule_id     = local.resources.data_collection_rule_ids.vminsights
    ama_change_tracking_data_collection_rule_id = local.resources.data_collection_rule_ids.changetracking
    ama_mdfc_sql_data_collection_rule_id        = local.resources.data_collection_rule_ids.defendersql
    # Private DNS ゾーン
    private_dns_zone_subscription_id     = module.config.subscriptions.connectivity
    private_dns_zone_resource_group_name = local.resources.dns_resource_group_name
    private_dns_zone_region              = local.location
    # DDoS 保護プラン
    ddos_protection_plan_id = local.resources.ddos_protection_plan_id
    # ポリシーが各サブスクリプションに作るリソースグループ
    resource_group_location                   = local.location
    resource_group_name_mdfc                  = local.resources.defender_export_resource_group_name
    resource_group_name_service_health_alerts = local.resources.service_health_resource_group_name
    # Defender for Cloud の通知先
    email_security_contact = join(";", local.contacts.security)
  }
  policy_default_values = {
    for name, value in local.default_values : name => jsonencode({ value = value })
  }

  # 切り替え項目が無効のときに、割り当てないもの（config/policy.yaml の gated_assignments）。
  excluded_assignments = toset(module.config.excluded_policy_assignments)

  # Defender for Cloud の有料プラン。有効・無効は、切り替え項目 defender_paid_plans で決める。
  # ライブラリの割り当てやイニシアティブの既定には任せず、すべてに値を渡す
  # （既定が有効のプランがあり、修復タスクがそれを有効にしてしまうため）。
  defender_plan_parameters = [
    "enableAscForAI",
    "enableAscForServers",
    "enableAscForServersVulnerabilityAssessments",
    "enableAscForSql",
    "enableAscForSqlOnVm",
    "enableAscForOssDb",
    "enableAscForCosmosDbs",
    "enableAscForAppServices",
    "enableAscForStorage",
    "enableAscForContainers",
    "enableAscForKeyVault",
    "enableAscForArm",
    "enableAscForCspm",
  ]

  # ライブラリの割り当てが持つ仮の値のうち、使われないので落とすもの（割り当て名 => パラメーター名の正規表現）。
  unused_parameters = {
    # ゾーンごとの ID。ゾーンの置き場所（サブスクリプション、リソースグループ、リージョン）を
    # 渡しているので、ポリシーはそこから ID を組み立てる。ゾーンごとの値は読まれない。
    "Deploy-Private-DNS-Zones" = "PrivateDnsZoneId[0-9]*$"
  }

  # ネットワークのガードレールに含まれる「VNet を DDoS 保護プランに関連付ける」ポリシー。
  # プランがないときは、この 1 本だけを無効にする。
  ddos_plan_exists = local.toggles.ddos_protection == "network"
  network_guardrail = {
    policy_assignments = {
      "Enforce-GR-Network0" = {
        parameters = {
          ddosPlanResourceId = jsonencode({ value = local.ddos_plan_exists ? local.resources.ddos_protection_plan_id : "" })
          vnetModifyDdos     = jsonencode({ value = local.ddos_plan_exists ? "Modify" : "Disabled" })
        }
      }
    }
  }

  # 割り当てのパラメーターのうち、「既定値」では渡せないもの。
  policy_assignments_to_modify = {
    (local.hierarchy.groups["platform"].id)     = local.network_guardrail
    (local.hierarchy.groups["landingzones"].id) = local.network_guardrail
    (local.hierarchy.top_id) = {
      policy_assignments = merge(
        {
          # 監査ログの送り先（この基盤だけの割り当てなので、ライブラリの「既定値」では渡らない）
          "Deploy-Diag-LogsAudit" = {
            parameters = {
              logAnalytics = jsonencode({ value = local.resources.log_analytics_workspace_id })
            }
          }
          # サービス正常性のアラートの通知先
          "Deploy-SvcHealth-BuiltIn" = {
            parameters = {
              actionGroupResources = jsonencode({
                value = {
                  actionGroupEmail    = local.contacts.platform_alerts
                  webhookServiceUri   = []
                  eventHubResourceId  = []
                  logicappResourceId  = ""
                  logicappCallbackUrl = ""
                  functionResourceId  = ""
                  functionTriggerUrl  = ""
                }
              })
            }
          }
        },
        {
          for name in ["Deploy-MDFC-Config-H224"] : name => {
            parameters = {
              for parameter in local.defender_plan_parameters :
              parameter => jsonencode({ value = local.toggles.defender_paid_plans ? "DeployIfNotExists" : "Disabled" })
            }
          }
        },
      )
    }
  }
}
