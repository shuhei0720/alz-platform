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

output "control_plane_subscription_id" {
  description = "常設部分（ポータル、state、CI 用の ID）を置くサブスクリプション ID。"
  value       = local.platform.control_plane.subscription_id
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

output "contacts" {
  description = "通知先のメールアドレス。"
  value       = local.platform.contacts
}

output "tags" {
  description = "全リソースに付ける共通タグ。"
  value       = local.platform.tags
}
