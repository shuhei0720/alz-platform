// 初期設定アプリの Container App。進み具合とトークンはメモリーに持つので、いつも 1 つだけ動かす。
param location string
param tags object
param name string
param environmentId string
param identityId string
param env object

resource app 'Microsoft.App/containerApps@2025-01-01' = {
  name: name
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identityId}': {}
    }
  }
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        transport: 'http'
        allowInsecure: false
      }
    }
    template: {
      containers: [
        {
          name: 'setup'
          image: 'mcr.microsoft.com/azurelinux/base/python:3.12'
          command: [
            'python3'
            '-c'
            loadTextContent('start.py')
          ]
          env: [
            for item in items(env): {
              name: item.key
              value: item.value
            }
          ]
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
    }
  }
}
