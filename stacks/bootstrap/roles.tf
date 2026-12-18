# CI 用の ID に与える権限。ここにないロールは与えない。

locals {
  role = {
    contributor                   = "b24988ac-6180-42a0-ab88-20f7382dd24c"
    cost_management_contributor   = "434105ed-43f6-45c7-a02f-909b2ba83430"
    monitoring_contributor        = "749f88d5-cbae-40b8-bcfc-e573ddc772fa"
    resource_policy_contributor   = "36243c78-bf99-498c-9df9-86d9f8d28608"
    rbac_administrator            = "f58310d9-a9f6-439a-9e8d-f62e7b41a168"
    storage_blob_data_contributor = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"
    # このスタックが作るロール（下の network_manager_scope_role）。
    network_manager_scope = uuidv5(local.assignment_namespace, "${local.anchors["root"]}/network-manager-scope")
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

  # governance はポリシーだけを扱う。範囲は、種まきが作った最上位の管理グループの下だけ。
  # 管理グループの作成とサブスクリプションの配置は、bootstrap の ID が行う（stacks/management-groups）。
  governance_assignments = flatten([
    for key, scope in local.anchors : [
      { scope_key = key, scope = scope, role = "resource_policy_contributor", condition = null },
      { scope_key = key, scope = scope, role = "rbac_administrator", condition = local.policy_assignee_condition },
    ]
  ])

  # management は、管理用とセキュリティ用のサブスクリプションにリソースを作る。
  # ロールの割り当てはできない（共同作成者には、その権限がない）。
  # 予算は基盤用サブスクリプションのすべてに置くので、残りの 2 つには、予算を扱えるロールだけを与える。
  # 管理グループの操作ログを送る診断設定のために、本番の階層に、監視の設定だけを扱えるロールを与える。
  management_assignments = concat(
    [
      for name, subscription_id in module.config.subscriptions : {
        scope_key = name
        scope     = "/subscriptions/${subscription_id}"
        role      = contains(["management", "security"], name) ? "contributor" : "cost_management_contributor"
        condition = null
      }
    ],
    [{ scope_key = "root", scope = local.anchors["root"], role = "monitoring_contributor", condition = null }],
  )

  # connectivity は、接続用サブスクリプションにリソースを作る。
  # ネットワークの管理（AVNM）の範囲は本番の階層の全体。範囲に管理グループを指定するには、
  # その管理グループで仮想ネットワークに書き込める必要があるので、その操作だけのロールを与える。
  # 管理グループへのリソースプロバイダーの登録は、種まきが行う。
  connectivity_assignments = [
    { scope_key = "connectivity", scope = "/subscriptions/${module.config.subscriptions.connectivity}", role = "contributor", condition = null },
    { scope_key = "root", scope = local.anchors["root"], role = "network_manager_scope", condition = null },
  ]

  assignments = merge(
    {
      for item in local.governance_assignments :
      "governance/${item.scope_key}/${item.role}" => merge(item, { identity = "governance" })
    },
    {
      for item in local.management_assignments :
      "management/${item.scope_key}/${item.role}" => merge(item, { identity = "management" })
      if contains(local.identities, "management")
    },
    {
      for item in local.connectivity_assignments :
      "connectivity/${item.scope_key}/${item.role}" => merge(item, { identity = "connectivity" })
      if contains(local.identities, "connectivity")
    },
    # 各 ID は、自分が apply するスタックの state だけを書ける。
    # 種まきが作った ID（bootstrap）は、ストレージアカウント全体に同じロールを持つので、ここでは与えない。
    {
      for stack, identity in local.stacks :
      "${identity}/state-${stack}/storage_blob_data_contributor" => {
        identity = identity
        # コンテナーの ID は命名規則から組み立てる。plan の時点でスコープとロールが決まり、検査できる。
        scope     = "${local.state_containers_parent}/containers/${module.config.state_container_prefix}${stack}"
        role      = "storage_blob_data_contributor"
        condition = null
      } if contains(local.identities, identity)
    },
  )

  # ロール割り当ての名前（GUID）を決めるための名前空間。変えると、割り当てが作り直しになる。
  assignment_namespace = "0f3b4e0c-63b4-4b0e-9d8e-3f2f3d5b7c21"
}

# ネットワークの管理（AVNM）の範囲に管理グループを指定するためのロール。
# Azure は、範囲に指定する管理グループで「仮想ネットワークへの書き込み」を許可されていることを求める。
# 組み込みロールでこれを満たすのは、ネットワーク共同作成者など範囲の広いものだけなので、この操作だけのロールを作る。
resource "azapi_resource" "network_manager_scope_role" {
  type      = "Microsoft.Authorization/roleDefinitions@2022-04-01"
  parent_id = local.anchors["root"]
  name      = local.role["network_manager_scope"]

  body = {
    properties = {
      roleName         = "${module.config.root_id}-network-manager-scope"
      description      = "ネットワークの管理（AVNM）が、この管理グループを範囲にするために要る操作だけを持つ。"
      type             = "CustomRole"
      assignableScopes = [local.anchors["root"]]
      permissions = [{
        actions        = ["Microsoft.Network/virtualNetworks/write"]
        notActions     = []
        dataActions    = []
        notDataActions = []
      }]
    }
  }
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

  depends_on = [azapi_resource.state_container, azapi_resource.network_manager_scope_role]

  # 割り当て先は更新できない。ID を作り直したときは、割り当ても作り直す。
  replace_triggers_refs = ["properties.principalId"]

  # 作ったばかりの ID やロールが、ロール割り当て側からまだ見えないことがある。
  retry = {
    error_message_regex = ["PrincipalNotFound", "RoleDefinitionDoesNotExist"]
  }
}
