output "summary" {
  description = "適用した数。"
  value = {
    definitions      = length(local.definitions)
    set_definitions  = length(local.set_definitions)
    assignments      = length(local.assignments)
    role_assignments = length(local.role_assignments_on_groups)
  }
}

output "excluded_assignments" {
  description = "切り替え項目が無効なので、割り当てなかったもの。"
  value       = sort(local.excluded_assignments)
}

output "role_assignments_on_resources" {
  description = "対象が特定のリソースやリソースグループのロール割り当て。対象ができてから割り当てる。"
  value = [
    for key, item in local.role_assignments_on_resources : {
      assignment = item.assignment_key
      role_id    = item.role_id
      scope      = item.scope
    }
  ]
}
