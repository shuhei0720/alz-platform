# Private Link 用の Private DNS ゾーン。1 組だけ作り、全リージョンで共有する。
#
# - corp に作った Private Endpoint のレコードは、ポリシー（Deploy-Private-DNS-Zones）がここに登録する。
#   ゾーンの一覧は、そのポリシーが登録先にするものと同じにする（実環境テストが、一致を確かめる）。
# - スポークからの名前解決は、払い出しがゾーンをスポークの VNet にリンクして行う。
#   ファイアウォールの DNS プロキシを使う構成（production）は、まだ作っていない。

locals {
  # Azure Backup のゾーン名に入る、リージョンの略号。ALZ のポリシーが持つ表と同じ値にする。
  backup_region_codes = {
    japaneast = "jpe"
    japanwest = "jpw"
  }

  # {regionName} と {regionCode} は、主リージョンの名前と略号に置き換える（ポリシーと同じ規則）。
  zone_names = [
    "privatelink.adf.azure.com",
    "privatelink.afs.azure.net",
    "privatelink.agentsvc.azure-automation.net",
    "privatelink.analysis.windows.net",
    "privatelink.api.azureml.ms",
    "privatelink.azconfig.io",
    "privatelink.azure-api.net",
    "privatelink.azure-automation.net",
    "privatelink.azure-devices-provisioning.net",
    "privatelink.azure-devices.net",
    "privatelink.azurecr.io",
    "privatelink.azuredatabricks.net",
    "privatelink.azurehdinsight.net",
    "privatelink.azurehealthcareapis.com",
    "privatelink.azureiotcentral.com",
    "privatelink.azurewebsites.net",
    "privatelink.batch.azure.com",
    "privatelink.blob.core.windows.net",
    "privatelink.cassandra.cosmos.azure.com",
    "privatelink.cognitiveservices.azure.com",
    "privatelink.database.windows.net",
    "privatelink.datafactory.azure.net",
    "privatelink.dev.azuresynapse.net",
    "privatelink.dfs.core.windows.net",
    "privatelink.dicom.azurehealthcareapis.com",
    "privatelink.digitaltwins.azure.net",
    "privatelink.directline.botframework.com",
    "privatelink.documents.azure.com",
    "privatelink.dp.kubernetesconfiguration.azure.com",
    "privatelink.eventgrid.azure.net",
    "privatelink.file.core.windows.net",
    "privatelink.grafana.azure.com",
    "privatelink.gremlin.cosmos.azure.com",
    "privatelink.guestconfiguration.azure.com",
    "privatelink.his.arc.azure.com",
    "privatelink.managedhsm.azure.net",
    "privatelink.media.azure.net",
    "privatelink.mongo.cosmos.azure.com",
    "privatelink.monitor.azure.com",
    "privatelink.mysql.database.azure.com",
    "privatelink.notebooks.azure.net",
    "privatelink.ods.opinsights.azure.com",
    "privatelink.oms.opinsights.azure.com",
    "privatelink.openai.azure.com",
    "privatelink.pbidedicated.windows.net",
    "privatelink.postgres.cosmos.azure.com",
    "privatelink.postgres.database.azure.com",
    "privatelink.prod.migration.windowsazure.com",
    "privatelink.purview.azure.com",
    "privatelink.purviewstudio.azure.com",
    "privatelink.queue.core.windows.net",
    "privatelink.redis.azure.net",
    "privatelink.redis.cache.windows.net",
    "privatelink.search.windows.net",
    "privatelink.service.signalr.net",
    "privatelink.servicebus.windows.net",
    "privatelink.services.ai.azure.com",
    "privatelink.siterecovery.windowsazure.com",
    "privatelink.sql.azuresynapse.net",
    "privatelink.table.core.windows.net",
    "privatelink.table.cosmos.azure.com",
    "privatelink.token.botframework.com",
    "privatelink.vaultcore.azure.net",
    "privatelink.web.core.windows.net",
    "privatelink.webpubsub.azure.com",
    "privatelink.wvd.microsoft.com",
    "privatelink.{regionCode}.backup.windowsazure.com",
    "privatelink.{regionName}.azmk8s.io",
    "privatelink.{regionName}.kusto.windows.net",
    "{regionName}.data.privatelink.azurecr.io",
  ]

  zones = toset([
    for name in local.zone_names :
    replace(replace(name, "{regionName}", local.location), "{regionCode}", local.backup_region_codes[local.location])
  ])
}

resource "azapi_resource" "dns_group" {
  type      = "Microsoft.Resources/resourceGroups@2025-04-01"
  parent_id = local.subscription_id
  name      = local.resources.dns_resource_group_name
  location  = local.location
  tags      = local.tags

  depends_on = [azapi_resource_action.provider]
}

resource "azapi_resource" "zone" {
  for_each = local.zones

  type      = "Microsoft.Network/privateDnsZones@2024-06-01"
  parent_id = azapi_resource.dns_group.id
  name      = each.key
  location  = "global"
  tags      = local.tags

  # 作った直後のゾーンは、読み取りが「見つからない」になることがある。待ってやり直す。
  # やり直さないと、ゾーンはあるのに state に入らず、次の apply が「すでにある」で止まる。
  retry = { error_message_regex = concat(local.retry_not_ready, ["ResourceNotFound"]) }
}
