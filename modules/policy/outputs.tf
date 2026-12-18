output "summary" {
  description = "適用した数。"
  value = {
    definitions      = length(local.definitions)
    set_definitions  = length(local.set_definitions)
    assignments      = length(local.assignments)
    role_assignments = length(local.role_assignments_to_create)
  }
}

output "excluded_assignments" {
  description = "切り替え項目が無効なので、割り当てなかったもの。"
  value       = sort(local.excluded_assignments)
}

output "role_assignments_waiting" {
  description = "対象のリソースがまだないので、割り当てていないロール割り当て。検証用の階層では、対象が特定のリソースのものすべて。"
  value = [
    for key, item in local.role_assignments_waiting : {
      assignment = item.assignment_key
      role_id    = item.role_id
      scope      = item.scope
    }
  ]
}
