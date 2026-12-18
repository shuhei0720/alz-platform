# Defender for Cloud の設定。
#
# - 脅威を検知するプラン（有料）。有効にするのは、設定に書いたものだけ
# - 通知先
#
# どちらも、サブスクリプションに初めからある「設定」で、リソースのように作ったり消したりはできない。
# そこで、設定する操作と、削除のときに元へ戻す操作を、別々に書く。
# 設定に書いていないプランには触らない。

locals {
  selected_plans = var.defender_plans == null ? module.config.toggles.defender_plans : var.defender_plans

  # キーは Azure 側のプランの名前。段階を変えたとき（サーバーの P1 から P2 など）に、
  # 「消してから作る」ではなく、同じ設定の更新になる。
  plans = {
    for key in local.selected_plans :
    module.config.defender_plans[key].name => module.config.defender_plans[key]
  }

  # 通知は、基盤のセキュリティ担当に届く。払い出したサブスクリプションでは、責任者にも届く。
  emails = distinct(concat(module.config.contacts.security, var.owner == null ? [] : [var.owner]))

  contact_id = "${var.subscription_id}/providers/Microsoft.Security/securityContacts/default"
}

# --- プラン ---------------------------------------------------------------------

# 有効にする。手で変えられたら、次の plan に差分として出る。
resource "azapi_update_resource" "plan" {
  for_each = local.plans

  type        = "Microsoft.Security/pricings@2026-07-01"
  resource_id = "${var.subscription_id}/providers/Microsoft.Security/pricings/${each.key}"

  body = {
    properties = merge(
      { pricingTier = "Standard" },
      each.value.sub_plan == null ? {} : { subPlan = each.value.sub_plan },
      length(each.value.extensions) == 0 ? {} : {
        extensions = [
          for name, enabled in each.value.extensions : { name = name, isEnabled = enabled ? "True" : "False" }
        ]
      },
    )
  }

  retry = { error_message_regex = var.retry_errors }
}

# 削除のとき（設定からプランを外したときも）は、無料の段階に戻す。
resource "azapi_resource_action" "plan_off" {
  for_each = local.plans

  type        = "Microsoft.Security/pricings@2026-07-01"
  resource_id = "${var.subscription_id}/providers/Microsoft.Security/pricings/${each.key}"
  method      = "PUT"
  when        = "destroy"

  body = {
    properties = { pricingTier = "Free" }
  }
}

# --- 通知先 ---------------------------------------------------------------------

# 重大度が高い警告を、基盤のセキュリティ担当と、サブスクリプションの所有者に知らせる。
# すでに設定があっても、この内容に置き換える（既存のサブスクリプションを使うときのため）。
# 外から変えられても、plan の差分には出ない。置き直すときは、main.tf の placement を上げる。
resource "azapi_resource_action" "contact" {
  for_each = toset([local.placement])

  type        = "Microsoft.Security/securityContacts@2023-12-01-preview"
  resource_id = local.contact_id
  method      = "PUT"

  body = {
    properties = {
      emails    = join(";", local.emails)
      isEnabled = true
      notificationsByRole = {
        state = "On"
        roles = ["Owner"]
      }
      notificationsSources = [
        { sourceType = "Alert", minimalSeverity = "High" },
        { sourceType = "AttackPath", minimalRiskLevel = "Critical" },
      ]
    }
  }

  retry = { error_message_regex = var.retry_errors }
}

# 削除のときは、通知先の設定を消す。
resource "azapi_resource_action" "contact_off" {
  type        = "Microsoft.Security/securityContacts@2023-12-01-preview"
  resource_id = local.contact_id
  method      = "DELETE"
  when        = "destroy"
}
