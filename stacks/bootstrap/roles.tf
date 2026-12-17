# CI 用の ID に与える権限。ここにないロールは与えない。

locals {
  role = {
    management_group_contributor  = "5d58bcaf-24a5-4b20-bdb6-eed9f69fbe4c"
    resource_policy_contributor   = "36243c78-bf99-498c-9df9-86d9f8d28608"
    rbac_administrator            = "f58310d9-a9f6-439a-9e8d-f62e7b41a168"
    storage_blob_data_contributor = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"
  }

  # すべての CI 用の ID。governance は、これらにロールを割り当てられない（自分の権限を広げられない）。
  cicd_principal_ids = sort(concat(
    [for identity in data.azapi_resource.seed_identity : identity.output.properties.principalId],
    [for identity in azapi_resource.identity : identity.output.properties.principalId],
  ))

  # governance がロールを割り当て・削除できる相手と、ロールの範囲。
  # - 割り当て先は、サービスプリンシパル（ポリシーのマネージド ID）だけ。人やグループは不可
  # - ロールは、config/policy-roles.yaml にあるものだけ
  # - CI 用の ID には割り当てられない
  policy_assignee_rule = {
    for target in ["Request", "Resource"] : target => join(" AND ", [
      "@${target}[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${join(", ", module.config.policy_role_ids)}}",
      "@${target}[Microsoft.Authorization/roleAssignments:PrincipalType] ForAnyOfAnyValues:StringEqualsIgnoreCase {'ServicePrincipal'}",
      "@${target}[Microsoft.Authorization/roleAssignments:PrincipalId] ForAnyOfAllValues:GuidNotEquals {${join(", ", local.cicd_principal_ids)}}",
    ])
  }
  policy_assignee_condition = join(" AND ", [
    "((!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})) OR (${local.policy_assignee_rule["Request"]}))",
    "((!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})) OR (${local.policy_assignee_rule["Resource"]}))",
  ])

  governance_assignments = concat(
    # 管理グループとポリシーの管理。範囲は、種まきが作った最上位の管理グループの下だけ。
    flatten([
      for key, scope in local.anchors : [
        { scope_key = key, scope = scope, role = "management_group_contributor", condition = null },
        { scope_key = key, scope = scope, role = "resource_policy_contributor", condition = null },
        { scope_key = key, scope = scope, role = "rbac_administrator", condition = local.policy_assignee_condition },
      ]
    ]),
    # 基盤用サブスクリプションを管理グループへ配置するには、サブスクリプション側でロールを割り当てる権限が要る。
    [
      for name, scope in local.platform_subscriptions :
      { scope_key = name, scope = scope, role = "rbac_administrator", condition = local.policy_assignee_condition }
    ],
  )

  assignments = merge(
    {
      for item in local.governance_assignments :
      "governance/${item.scope_key}/${item.role}" => merge(item, { identity = "governance" })
    },
    # 各 ID は、自分が apply するスタックの state だけを書ける。
    {
      for stack, identity in local.stacks :
      "${identity}/state-${stack}/storage_blob_data_contributor" => {
        identity = identity
        # コンテナーの ID は命名規則から組み立てる。plan の時点でスコープとロールが決まり、検査できる。
        scope     = "${local.state_containers_parent}/containers/${module.config.state_container_prefix}${stack}"
        role      = "storage_blob_data_contributor"
        condition = null
      }
    },
  )

  # ロール割り当ての名前（GUID）を決めるための名前空間。変えると、割り当てが作り直しになる。
  assignment_namespace = "0f3b4e0c-63b4-4b0e-9d8e-3f2f3d5b7c21"
}

resource "azapi_resource" "role_assignment" {
  for_each = local.assignments

  type      = "Microsoft.Authorization/roleAssignments@2022-04-01"
  parent_id = each.value.scope
  name      = uuidv5(local.assignment_namespace, each.key)

  body = {
    properties = merge(
      {
        # サブスクリプションより下のスコープでは、Azure はサブスクリプションつきの ID を返す。同じ形で書く。
        roleDefinitionId = "${try(regex("^/subscriptions/[^/]+", each.value.scope), "")}/providers/Microsoft.Authorization/roleDefinitions/${local.role[each.value.role]}"
        principalId      = azapi_resource.identity[each.value.identity].output.properties.principalId
        principalType    = "ServicePrincipal"
      },
      each.value.condition == null ? {} : {
        condition        = each.value.condition
        conditionVersion = "2.0"
      },
    )
  }

  depends_on = [azapi_resource.state_container]

  # 割り当て先は更新できない。ID を作り直したときは、割り当ても作り直す。
  replace_triggers_refs = ["properties.principalId"]

  # 作ったばかりの ID が、ロール割り当て側からまだ見えないことがある。
  retry = {
    error_message_regex = ["PrincipalNotFound"]
  }
}
