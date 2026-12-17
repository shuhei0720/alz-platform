# リポジトリの config/ をそのまま読めること。
run "repository_config" {
  command = plan

  variables {
    config_dir = "../../config"
  }

  assert {
    condition     = contains(["free", "production"], output.profile)
    error_message = "profile は free か production のはず"
  }

  assert {
    condition     = output.primary_region == "japaneast"
    error_message = "primary のリージョンは japaneast のはず"
  }

  assert {
    condition     = output.tags.deployed_by == "terraform"
    error_message = "共通タグに deployed_by = terraform が必要"
  }
}

# 上書きが、プロファイル < 全体 < リージョン の順に効くこと。
run "overrides" {
  command = plan

  variables {
    config_dir   = "./tests/fixtures/overrides"
    profiles_dir = "../../config/profiles"
  }

  assert {
    condition     = output.toggles.bastion == true && output.toggles.sentinel == true
    error_message = "全体の上書き（bastion, sentinel）が効いていない"
  }

  assert {
    condition     = output.toggles.firewall == false
    error_message = "free の既定値（firewall = false）のままのはず"
  }

  assert {
    condition     = output.regions.japaneast.toggles.firewall == false
    error_message = "上書きのない japaneast は全体の値のはず"
  }

  assert {
    condition = (
      output.regions.japanwest.toggles.firewall == true &&
      output.regions.japanwest.toggles.firewall_sku == "Premium"
    )
    error_message = "japanwest のリージョン単位の上書きが効いていない"
  }

  assert {
    condition     = output.regions.japanwest.toggles.bastion == true
    error_message = "全体の上書きはリージョンにも引き継がれるはず"
  }

  assert {
    condition     = !contains(keys(output.regions.japaneast.toggles), "sentinel")
    error_message = "リージョンの値にはリージョン単位の項目だけが入るはず"
  }
}
