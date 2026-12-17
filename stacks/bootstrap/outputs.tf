output "identities" {
  description = "このスタックが作った CI 用の ID。名前（GitHub の環境名と同じ）ごとの、リソース ID、クライアント ID、プリンシパル ID。"
  value = {
    for name, identity in azapi_resource.identity : name => {
      id           = identity.id
      client_id    = identity.output.properties.clientId
      principal_id = identity.output.properties.principalId
    }
  }
}

output "state_containers" {
  description = "スタックごとの、state を置くコンテナーの名前。"
  value       = { for stack, container in azapi_resource.state_container : stack => container.name }
}
