output "summary" {
  description = "適用した数。"
  value       = module.policy.summary
}

output "excluded_assignments" {
  description = "切り替え項目が無効なので、割り当てなかったもの。"
  value       = module.policy.excluded_assignments
}

output "role_assignments_on_resources" {
  description = "対象が特定のリソースやリソースグループのロール割り当て。対象ができてから割り当てる。"
  value       = module.policy.role_assignments_on_resources
}
