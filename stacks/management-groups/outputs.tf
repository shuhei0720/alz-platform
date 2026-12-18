output "management_group_ids" {
  description = "このスタックが作った管理グループの ID。"
  value       = sort(keys(local.groups))
}

output "placements" {
  description = "基盤用サブスクリプションを置いた管理グループ。"
  value       = { for name, placement in local.placements : name => placement.group_id }
}
