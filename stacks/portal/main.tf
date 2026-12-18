# セルフサービスポータル。常設部分に置く（基盤を削除しても残す）。基盤がなくても動く。
#
# - Container App。コンテナーイメージを作らず、Microsoft が配っている Python のイメージを使う。
#   アプリは、起動のときにストレージから読む（docs/adr/ADR-0032-portal-release-without-registry.md）
# - サインインの設定（Container Apps の組み込み認証）
#
# 置き場所（リソースグループ、ストレージ、Container Apps の環境）とサインイン用のアプリ登録は種まきが、
# ID と権限は bootstrap スタックが作る。このスタックは、それらを命名規則から決まる ID で参照する。

module "config" {
  source     = "../../modules/config"
  config_dir = "${path.root}/../../config"
}

variable "release" {
  description = "使う配布物の名前（コミット ID）。ポータルのパイプラインが、ストレージに置いてから渡す。"
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("^[0-9a-f]{40}$", var.release))
    error_message = "release には、コミット ID（16 進数 40 文字）を渡す。"
  }
}

locals {
  portal = module.config.portal
  seed   = module.config.seed

  # Python の版は、配布物を作るときの版（src/alzkit/release.py の PYTHON_VERSION）と合わせる。
  # 版の末尾（修正の番号）は固定しない。OS と Python の修正は、次の起動から入る。
  image = "mcr.microsoft.com/azurelinux/base/python:3.12"
  port  = 8000

  # 種まきがまだ、またはポータルに対応する前の種まきのままだと、ない。
  client_id = try(local.seed.portal_client_id, null)
}

resource "azapi_resource" "app" {
  type      = "Microsoft.App/containerApps@2026-07-01"
  parent_id = local.portal.resource_group_id
  name      = local.portal.app_name
  location  = module.config.control_plane.location
  tags      = module.config.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [local.portal.identity_id]
  }

  body = {
    properties = {
      environmentId       = local.portal.environment_id
      workloadProfileName = "Consumption"
      configuration = {
        # 新しい配布物に替えたら、古いリビジョンは止める。
        activeRevisionsMode = "Single"
        ingress = {
          external      = true
          targetPort    = local.port
          transport     = "auto"
          allowInsecure = false
          traffic       = [{ latestRevision = true, weight = 100 }]
        }
      }
      template = {
        containers = [{
          name  = "portal"
          image = local.image
          # 配布物を読んで展開し、アプリを起動する。
          command = ["python3", "-c", file("${path.module}/start.py")]
          env = [
            { name = "ALZPORTAL_IDENTITY", value = local.portal.identity_id },
            {
              name  = "ALZPORTAL_RELEASE_URL"
              value = "https://${local.portal.storage_account_name}.blob.core.windows.net/${local.portal.releases_container_name}/${var.release}.tar.gz"
            },
            { name = "PORT", value = tostring(local.port) },
          ]
          resources = { cpu = 0.5, memory = "1Gi" }
        }]
        # アクセスがなければ 0 まで縮小する。使っていない間は、費用がかからない。
        scale = { minReplicas = 0, maxReplicas = 2 }
      }
    }
  }

  response_export_values = ["properties.configuration.ingress.fqdn"]

  # このスタックの ID へのロールの割り当て（bootstrap スタック）は、効くまでに数分かかることがある。
  retry = {
    error_message_regex = ["AuthorizationFailed", "LinkedAuthorizationFailed"]
  }

  timeouts {
    create = "20m"
    update = "20m"
  }

  lifecycle {
    precondition {
      condition     = local.client_id != null
      error_message = "config/seed.yaml に portal_client_id がない。種まき（uv run alzkit seed apply）を実行して、結果をコミットする。"
    }
    # サインイン用のアプリ登録には、種まきがこのホスト名を登録している。違うと、サインインできない。
    postcondition {
      condition     = self.output.properties.configuration.ingress.fqdn == try(local.seed.portal_hostname, null)
      error_message = "ポータルのホスト名が、config/seed.yaml の portal_hostname と違う。種まき（uv run alzkit seed apply）をやり直して、結果をコミットする。"
    }
  }
}

# サインインしていないリクエストは、アプリに届く前に、Entra ID のサインイン画面へ送る。
# アプリは、ここを通ってきたリクエストだけを、サインイン済みとして扱う（src/alzportal/auth.py の from_sign_in）。
resource "azapi_resource" "auth" {
  type      = "Microsoft.App/containerApps/authConfigs@2026-07-01"
  parent_id = azapi_resource.app.id
  name      = "current"

  body = {
    properties = {
      platform = { enabled = true }
      globalValidation = {
        unauthenticatedClientAction = "RedirectToLoginPage"
        redirectToProvider          = "azureactivedirectory"
      }
      httpSettings = { requireHttps = true }
      identityProviders = {
        azureActiveDirectory = {
          enabled = true
          # シークレットを持たない。サインインの結果は、ID トークンで受け取る。
          registration = {
            clientId     = local.client_id
            openIdIssuer = "https://login.microsoftonline.com/${module.config.tenant_id}/v2.0"
          }
          validation = {
            allowedAudiences = [local.client_id]
            # 受け付けるのは、ポータル自身のサインインと、読み取り専用の CI 用の ID（実環境の画面のテスト）だけ。
            # テナントのほかのアプリが取ったトークンは、受け付けない。
            defaultAuthorizationPolicy = {
              allowedApplications = [local.client_id, local.seed.plan_client_id]
            }
          }
        }
      }
    }
  }
}
