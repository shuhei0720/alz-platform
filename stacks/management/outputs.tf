output "log_analytics_workspace_id" {
  description = "運用ログ用のワークスペースのリソース ID。"
  value       = azapi_resource.workspace.id
}

output "log_analytics_workspace_customer_id" {
  description = "運用ログ用のワークスペースの ID（検索や取り込みで使う GUID）。"
  value       = azapi_resource.workspace.output.properties.customerId
}

output "data_collection_rule_ids" {
  description = "作成したデータ収集ルールのリソース ID。切り替え項目が無効なものは含まない。"
  value       = { for name, rule in azapi_resource.data_collection_rule : name => rule.id }
}
