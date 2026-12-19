# ポリシーの適用除外。定義の exemptions。
#
# - 期限は任意。書いたものは、期限の日の終わり（協定世界時）まで効き、過ぎたら次の実行で消す。
#   書いていないものは、定義から外すまで効く
# - 対象の割り当ては <管理グループ>/<割り当ての名前> で書く。ない割り当てや、割り当てにないポリシーを書くと、
#   plan が失敗する（マージの前に分かる）
# - 廃止した払い出しには作らない（廃止用の管理グループには、元の割り当てが掛からない）
#
# 作れるのは、払い出し用の ID だけ。サブスクリプションの所有者（利用者）は、管理グループの割り当てを
# 適用除外の対象に指定できないので、自分では作れない（docs/adr/ADR-0033-users-own-their-subscription.md）。
# Python の alzkit.exemptions.active、alzkit.naming.landing_zone と同じ規則。

locals {
  hierarchy = module.config.hierarchies["root"]

  exemptions = {
    for item in try(local.definition.exemptions, []) : item.name => {
      # 割り当ての管理グループ。root は、最上位の管理グループ。
      assignment_id = join("/", [
        startswith(item.assignment, "root/") ? local.hierarchy.top_resource_id : local.hierarchy.groups[split("/", item.assignment)[0]].resource_id,
        "providers/Microsoft.Authorization/policyAssignments",
        split("/", item.assignment)[1],
      ])
      # 範囲。サブスクリプションの全体か、リソースグループか、その中のリソース 1 つ。
      scope = join("", [
        local.subscription,
        try("/resourceGroups/${item.resource_group}", ""),
        try("/providers/${item.resource}", ""),
      ])
      category   = title(item.category)
      reason     = item.reason
      policies   = try(item.policies, null)
      expires_on = try("${item.expires}T23:59:59Z", null)
    }
    # 期限のないものは、遠い先の日付と比べる（いつも効く）。
    if !try(local.definition.decommissioned, false) && timecmp(plantimestamp(), try("${item.expires}T23:59:59Z", "9999-12-31T23:59:59Z")) < 0
  }
}

# 対象の割り当て。ない割り当てを書いていると、ここで plan が失敗する。
data "azapi_resource" "exempted_assignment" {
  for_each = toset([for item in local.exemptions : item.assignment_id])

  type        = "Microsoft.Authorization/policyAssignments@2026-07-01"
  resource_id = each.key

  response_export_values = ["properties.policyDefinitionId"]
}

# 割り当てているイニシアティブ。中のポリシーを選んで除外するとき（policies）に、その名前を確かめるために読む。
data "azapi_resource" "exempted_initiative" {
  for_each = {
    for id, assignment in data.azapi_resource.exempted_assignment :
    id => assignment.output.properties.policyDefinitionId
    if strcontains(lower(assignment.output.properties.policyDefinitionId), "/policysetdefinitions/")
  }

  type        = "Microsoft.Authorization/policySetDefinitions@2026-07-01"
  resource_id = each.value

  response_export_values = ["properties.policyDefinitions"]
}

locals {
  # 割り当てごとの、選んで除外できるポリシーの名前。ポリシー 1 つだけの割り当てでは、空。
  exemptable_policies = {
    for id in keys(data.azapi_resource.exempted_assignment) :
    id => try(sort(data.azapi_resource.exempted_initiative[id].output.properties.policyDefinitions[*].policyDefinitionReferenceId), [])
  }
}

resource "azapi_resource" "exemption" {
  for_each = local.exemptions

  type      = "Microsoft.Authorization/policyExemptions@2026-01-01-preview"
  parent_id = each.value.scope
  name      = each.key

  body = {
    properties = merge(
      {
        policyAssignmentId = data.azapi_resource.exempted_assignment[each.value.assignment_id].id
        exemptionCategory  = each.value.category
        displayName        = each.key
        description        = each.value.reason
      },
      # 期限を書いていなければ、期限なし。
      each.value.expires_on == null ? {} : { expiresOn = each.value.expires_on },
      # 省略すると、割り当ての全体を除外する。
      each.value.policies == null ? {} : { policyDefinitionReferenceIds = each.value.policies },
    )
  }

  # 割り当ては、その管理グループの下にある範囲にしか指定できない。置いてから作る。
  depends_on = [azapi_resource.placement]

  # 置いたばかりのサブスクリプションと、与えたばかりの権限は、反映されるまで少し時間がかかる。
  retry = {
    error_message_regex = concat(local.retry_not_ready, [
      "LinkedAuthorizationFailed",
      "is not at or under the policy assignment scope",
    ])
  }

  timeouts {
    create = "10m"
    update = "10m"
  }

  lifecycle {
    precondition {
      condition     = length(setsubtract(coalesce(each.value.policies, []), local.exemptable_policies[each.value.assignment_id])) == 0
      error_message = "適用除外 ${each.key} の policies に、割り当てにない名前があります。書ける名前（ポリシー 1 つだけの割り当てには、ない）:\n${join("\n", local.exemptable_policies[each.value.assignment_id])}"
    }
  }
}
