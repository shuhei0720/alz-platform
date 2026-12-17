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

# スタックの一覧（config/stacks.yaml）。
locals {
  stacks_path = "${var.config_dir}/stacks.yaml"
  stacks      = fileexists(local.stacks_path) ? yamldecode(file(local.stacks_path)).stacks : []
}
