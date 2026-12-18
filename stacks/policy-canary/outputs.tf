output "summary" {
  description = "適用した数。"
  value       = module.policy.summary
}

output "excluded_assignments" {
  description = "切り替え項目が無効なので、割り当てなかったもの。"
  value       = module.policy.excluded_assignments
}

output "role_assignments_waiting" {
  description = "対象のリソースがまだないので、割り当てていないロール割り当て。"
  value       = module.policy.role_assignments_waiting
}
