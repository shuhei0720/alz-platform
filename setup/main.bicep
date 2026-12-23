// 初期設定アプリ（src/alzsetup）を置く。README の「Azure に作る」ボタンが、これをビルドした
// azuredeploy.json を開く（docs/adr/ADR-0050-setup-from-a-button.md）。
//
// 作るもの:
// - アプリの登録と、マネージド ID を信頼する資格情報（秘密の文字列を持たない）
// - リソースグループ rg-alz-setup と、その中の Container App
//
// 初期設定が終わったら、アプリが自分で、全部消す。
//
// 直したら: az bicep build --file setup/main.bicep --outfile setup/azuredeploy.json
targetScope = 'subscription'

extension microsoftGraphV1

@description('Where the setup app fetches its package. / 初期設定アプリの配布物の URL。')
param packageUrl string = 'https://github.com/shuhei0720/alz-platform/releases/download/setup/alz-setup.tar.gz'

@description('Template repository (owner/name). / ひな形のリポジトリ（所有者/名前）。')
param templateRepository string = 'shuhei0720/alz-platform'

var location = deployment().location
var tags = {
  purpose: 'alz-setup'
}
var name = 'ca-alz-setup'
// Microsoft Graph と Azure Resource Manager の、アプリケーション ID。どのテナントでも同じ。
var graph = '00000003-0000-0000-c000-000000000000'
var arm = '797f4846-ba00-4fd7-ba43-dac1f8f63013'
// サインインで求める権限（src/alzsetup/signin.py の GRAPH_PERMISSIONS と同じ）。
var graphScopes = [
  'User.Read'
  'Application.ReadWrite.All'
  'AppRoleAssignment.ReadWrite.All'
  'DelegatedPermissionGrant.ReadWrite.All'
  'Policy.ReadWrite.Authorization'
  'AgentIdentity.DeleteRestore.All'
  'AgentIdentityBlueprint.DeleteRestore.All'
]

resource graphPrincipal 'Microsoft.Graph/servicePrincipals@v1.0' existing = {
  appId: graph
}

resource group 'Microsoft.Resources/resourceGroups@2025-04-01' = {
  name: 'rg-alz-setup'
  location: location
  tags: tags
}

module host 'host.bicep' = {
  scope: group
  params: {
    location: location
    tags: tags
  }
}

resource app 'Microsoft.Graph/applications@v1.0' = {
  uniqueName: 'alz-setup-${uniqueString(subscription().id)}'
  displayName: 'Azure Landing Zones setup'
  signInAudience: 'AzureADMyOrg'
  web: {
    redirectUris: [
      'https://${name}.${host.outputs.domain}/signin/callback'
    ]
  }
  requiredResourceAccess: [
    {
      resourceAppId: graph
      resourceAccess: [
        for scope in graphScopes: {
          type: 'Scope'
          id: first(filter(graphPrincipal.oauth2PermissionScopes, item => item.value == scope))!.id
        }
      ]
    }
    {
      resourceAppId: arm
      resourceAccess: [
        {
          type: 'Scope'
          // user_impersonation
          id: '41094075-9dad-400e-a0bd-54e686782033'
        }
      ]
    }
  ]

  // アプリであることは、Container App のマネージド ID で示す。
  resource credential 'federatedIdentityCredentials@v1.0' = {
    name: '${app.uniqueName}/setup'
    issuer: '${environment().authentication.loginEndpoint}${tenant().tenantId}/v2.0'
    subject: host.outputs.principalId
    audiences: [
      'api://AzureADTokenExchange'
    ]
  }
}

resource principal 'Microsoft.Graph/servicePrincipals@v1.0' = {
  appId: app.appId
}

module container 'app.bicep' = {
  scope: group
  params: {
    location: location
    tags: tags
    name: name
    environmentId: host.outputs.environmentId
    identityId: host.outputs.identityId
    env: {
      ALZSETUP_PACKAGE_URL: packageUrl
      ALZSETUP_TEMPLATE: templateRepository
      ALZSETUP_TENANT_ID: tenant().tenantId
      ALZSETUP_CLIENT_ID: app.appId
      ALZSETUP_OWNER_ID: deployer().objectId
      ALZSETUP_IDENTITY_CLIENT_ID: host.outputs.clientId
      ALZSETUP_IDENTITY_PRINCIPAL_ID: host.outputs.principalId
      ALZSETUP_RESOURCE_GROUP_ID: group.id
    }
  }
  dependsOn: [
    principal
  ]
}

@description('Open this to continue. / 続きは、この URL を開く。')
output url string = 'https://${name}.${host.outputs.domain}/'
