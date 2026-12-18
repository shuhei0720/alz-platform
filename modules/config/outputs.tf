output "root_id" {
  description = "最上位の管理グループ ID。リソース名の接頭辞にも使う。"
  value       = local.platform.root_id
}

output "root_display_name" {
  description = "最上位の管理グループの表示名。"
  value       = local.platform.root_display_name
}

output "tenant_id" {
  description = "テナント ID。"
  value       = local.platform.tenant_id
}

output "profile" {
  description = "選択中のプロファイル名。"
  value       = local.platform.profile
}

output "subscriptions" {
  description = "基盤のサブスクリプション ID（management / connectivity / identity / security）。"
  value       = local.platform.subscriptions
}

output "control_plane" {
  description = "常設部分（ポータル、state、CI 用の ID）の置き場所と、そこに置くリソースの名前。"
  value = {
    subscription_id            = local.control_plane_subscription_id
    location                   = one(local.primary_regions)
    resource_group_name        = local.control_plane_resource_group
    resource_group_id          = local.control_plane_resource_group_id
    state_storage_account_name = local.state_storage_account
    state_storage_account_id = join("/", [
      local.control_plane_resource_group_id,
      "providers/Microsoft.Storage/storageAccounts", local.state_storage_account,
    ])
    cicd_identity_id_prefix = join("/", [
      local.control_plane_resource_group_id,
      "providers/Microsoft.ManagedIdentity/userAssignedIdentities", "id-${local.root_id}-cicd-",
    ])
  }
}

output "github" {
  description = "このリポジトリの所有者・名前と、それぞれの ID。"
  value       = local.github
}

output "oidc_subject_prefix" {
  description = "GitHub Actions の OIDC トークンの subject のうち、環境名の手前まで。後ろに GitHub の環境名を付けて使う。"
  value = join("", [
    "repo:${local.github.owner}@${local.github.owner_id}/",
    "${local.github.repository}@${local.github.repository_id}:environment:",
  ])
}

output "management_group_ids" {
  description = "最上位の管理グループ ID。root は本番の階層、canary は検証用の階層。"
  value       = local.top_ids
}

output "hierarchies" {
  description = "管理グループの階層。root は本番、canary は検証用。groups は、最上位の下に作る管理グループ（キーは名前）。"
  value       = local.hierarchies
}

output "platform_resources" {
  description = "基盤のリソースの名前と ID。命名規則から決まるので、リソースがまだなくても参照できる。"
  value       = local.platform_resources
}

output "state_container_prefix" {
  description = "state を置くコンテナーの名前の接頭辞。後ろにスタック名を付けて使う。"
  value       = "tfstate-"
}

output "stacks" {
  description = "スタックの一覧（name、identity、layer、resource_types、resource_providers）。デプロイする順に並んでいる。"
  value       = local.stacks
}

output "policy_role_ids" {
  description = "ポリシーのマネージド ID に割り当ててよいロール定義の ID（GUID）。"
  value       = local.policy_role_ids
}

output "excluded_policy_assignments" {
  description = "切り替え項目が無効なので、割り当てないポリシーの割り当て名（config/policy.yaml）。"
  value       = local.excluded_policy_assignments
}

output "regions" {
  description = "リージョンごとの役割・短縮名・解決済みの切り替え項目。"
  value       = local.regions
}

output "primary_region" {
  description = "primary のリージョン名。"
  value       = one(local.primary_regions)
}

output "toggles" {
  description = "全体の解決済みの切り替え項目。"
  value       = local.toggles
}

output "budgets" {
  description = "基盤用サブスクリプションごとの、1 か月の予算（請求の通貨）。"
  value       = local.platform.budgets
}

output "logging" {
  description = "運用ログ用のワークスペースの設定（config/logging.yaml）。"
  value       = local.logging
}

output "contacts" {
  description = "通知先のメールアドレス。"
  value       = local.platform.contacts
}

output "tags" {
  description = "全リソースに付ける共通タグ。"
  value       = local.platform.tags
}
