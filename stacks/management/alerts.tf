# 基盤管理者への通知と、ログの取り込み量の見張り。

# 通知先。メールアドレスは config/settings.yaml の contacts.platform_alerts。
resource "azapi_resource" "action_group" {
  type      = "Microsoft.Insights/actionGroups@2023-01-01"
  parent_id = azapi_resource.logs_group.id
  name      = local.resources.platform_action_group_name
  location  = "global"
  tags      = local.tags

  body = {
    properties = {
      enabled = true
      # 12 文字まで。メールの件名と SMS に出る。
      groupShortName = substr("${local.root_id}-platform", 0, 12)
      emailReceivers = [
        for index, address in local.contacts.platform_alerts : {
          name                 = "platform-${index + 1}"
          emailAddress         = address
          useCommonAlertSchema = true
        }
      ]
    }
  }

  retry = {
    error_message_regex = local.retry_not_ready
  }

  depends_on = [azapi_resource_action.provider]
}

# 取り込み量が上限に近づいたら通知する。上限に達すると、その日の残りのログは取り込まれない。
# 上限のリセット時刻はワークスペースごとに決まっていて変えられないので、直近 24 時間の量で見る。
resource "azapi_resource" "log_cap_alert" {
  type      = "Microsoft.Insights/scheduledQueryRules@2026-03-01"
  parent_id = azapi_resource.logs_group.id
  name      = local.resources.log_cap_alert_name
  location  = local.location
  tags      = local.tags

  body = {
    kind = "LogAlert"
    properties = {
      displayName = "ログの取り込み量が 1 日あたりの上限に近づいた"
      description = join("", [
        "直近 24 時間の取り込み量が、上限（${local.logging.daily_cap_gb} GB）の ",
        "${local.logging.daily_cap_alert_percent}% を超えた。上限に達すると、その日の残りのログは取り込まれない。",
        "増えたテーブルを Usage で確かめ、原因を止めるか、config/logging.yaml の上限を見直す。",
      ])
      severity = 2
      enabled  = true
      scopes   = [azapi_resource.workspace.id]
      # 1 時間ごとに確かめる。Usage は 1 時間ごとに更新される。
      evaluationFrequency = "PT1H"
      windowSize          = "P1D"
      criteria = {
        allOf = [{
          # Quantity の単位は MB。
          query               = "Usage | where IsBillable == true | summarize IngestedGB = sum(Quantity) / 1000.0"
          metricMeasureColumn = "IngestedGB"
          timeAggregation     = "Maximum"
          operator            = "GreaterThan"
          threshold           = local.logging.daily_cap_alert_gb
          failingPeriods = {
            numberOfEvaluationPeriods = 1
            minFailingPeriodsToAlert  = 1
          }
        }]
      }
      autoMitigate = true
      actions = {
        actionGroups = [azapi_resource.action_group.id]
      }
    }
  }

  retry = {
    error_message_regex = local.retry_not_ready
  }
}
