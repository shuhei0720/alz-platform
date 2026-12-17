# 基盤設定を読み、切り替え項目を解決する。全スタックがこのモジュールを通して設定を読む。
#
# 解決の規則（Python の alzkit.config と同じ。tests/unit/test_terraform_parity.py が一致を確認する）:
#   1. 全体の値       = プロファイルの既定値 に toggle_overrides を上書き
#   2. リージョンの値 = 全体の値のうちリージョン単位の項目 に、そのリージョンの toggle_overrides を上書き

locals {
  profiles_dir = coalesce(var.profiles_dir, "${var.config_dir}/profiles")
  schemas_dir  = coalesce(var.schemas_dir, "${path.module}/../../schemas")

  platform = yamldecode(file("${var.config_dir}/platform.yaml"))
  profile  = yamldecode(file("${local.profiles_dir}/${local.platform.profile}.yaml"))

  # リージョン単位で上書きできる項目は、スキーマの定義から読む。
  toggles_schema = jsondecode(file("${local.schemas_dir}/toggles.schema.json"))
  regional_keys  = keys(local.toggles_schema["$defs"]["regional_partial"]["properties"])

  toggles = merge(local.profile.toggles, try(local.platform.toggle_overrides, {}))

  regions = {
    for name, region in local.platform.regions : name => {
      role       = region.role
      short_name = region.short_name
      toggles = merge(
        { for key in local.regional_keys : key => local.toggles[key] },
        try(region.toggle_overrides, {}),
      )
    }
  }

  primary_regions = [for name, region in local.regions : name if region.role == "primary"]
}
