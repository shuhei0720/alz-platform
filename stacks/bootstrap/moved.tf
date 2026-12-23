# 前の版で、このスタックが作っていた ID を、種まきに渡す。
#
# management と vending、ポータルの ID は、種まきが作るようになった（main.tf の seed_identities）。
# 前の版の state には、このスタックのものとして残っている。消さずに、state からだけ外す。
# 前の版からの更新が済んでいれば（新しく始めた環境も）、何も起きない。

# removed は、for_each のキーを書けない。渡すものだけを別の名前に移してから、その名前ごと外す。
moved {
  from = azapi_resource.identity["management"]
  to   = azapi_resource.seeded_identity["management"]
}

moved {
  from = azapi_resource.identity["vending"]
  to   = azapi_resource.seeded_identity["vending"]
}

moved {
  from = azapi_resource.federated_credential["management"]
  to   = azapi_resource.seeded_credential["management"]
}

moved {
  from = azapi_resource.federated_credential["vending"]
  to   = azapi_resource.seeded_credential["vending"]
}

removed {
  from = azapi_resource.seeded_identity
  lifecycle {
    destroy = false
  }
}

removed {
  from = azapi_resource.seeded_credential
  lifecycle {
    destroy = false
  }
}

removed {
  from = azapi_resource.portal_identity
  lifecycle {
    destroy = false
  }
}
