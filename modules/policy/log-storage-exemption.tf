# ログの保存先のストレージ（運用ログのリソースグループ）を、ガードレールの
# 「信頼済みの Azure サービスの例外を拒否する」から外す（本番の階層だけ）。ADR-0041。
#
# VNet フローログ（Network Watcher）は、ストレージのファイアウォールの例外「信頼済みの Azure サービス」
# （networkAcls.bypass = AzureServices）がないと、書き込み先に指定できない（StorageCannotBeReached。実環境で確かめた）。
# Enforce-GR-Storage0 は、この例外を拒否する（Deny-Storage-NetworkAclsBypass。許すのは None だけ）。
# 外すのは、この 1 本だけ。公開アクセスの無効化、共有キーの禁止など、ほかのガードレールはそのまま効く。
#
# 範囲は、運用ログのリソースグループだけ。このスタックより先に、管理のスタックが作っている。
# ストレージより先に置く（ストレージを足すのは、この除外が入ってから。ADR-0041 の「入れる順番」）。

resource "azapi_resource" "log_storage_exemption" {
  count = var.hierarchy == "root" ? 1 : 0

  type      = "Microsoft.Authorization/policyExemptions@2026-01-01-preview"
  parent_id = local.resources.logs_resource_group_id
  name      = "log-storage-trusted-services"

  body = {
    properties = {
      policyAssignmentId           = azapi_resource.assignment["${local.hierarchy.groups["platform"].id}/Enforce-GR-Storage0"].id
      exemptionCategory            = "Mitigated"
      displayName                  = "ログの保存先のストレージへの、信頼済みの Azure サービスからの書き込み"
      description                  = "VNet フローログ（Network Watcher）は、信頼済みの Azure サービスの例外がないと書き込めない。公開アクセスは無効、共有キーは禁止のまま（ADR-0041）。"
      policyDefinitionReferenceIds = ["Deny-Storage-NetworkAclsBypass"]
    }
  }

  response_export_values = []
  retry = merge(local.retry, {
    error_message_regex = concat(local.retry.error_message_regex, ["PolicyAssignmentNotFound"])
  })
}
