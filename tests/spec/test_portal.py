"""ポータル（stacks/portal と、種まきが作る置き場所）の仕様。

デプロイした Container App と、そのサインインの設定が、設計どおりであることを確かめる。
画面の動きは、画面を通したテスト（tests/e2e）が確かめる。
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from conftest import PATHS

from alzkit import config, naming
from alzkit.arm import ArmClient
from alzkit.config import Platform
from alzkit.seed import KEY_VAULT_API, SIGNING_ACTIONS

CONTAINER_APPS_API = "2026-07-01"
STORAGE_API = "2026-09-01"


@pytest.fixture(scope="module")
def seed() -> dict[str, str]:
    return config.load_seed(PATHS.config)


@pytest.fixture(scope="module")
def app(arm: ArmClient, platform: Platform, eventually: Callable[..., Any]) -> dict[str, Any]:
    """Container App。新しいリビジョンが動き出すまで待つ。

    apply が終わっても、新しいリビジョンが起動を終えるまでは、前のリビジョンが応え続ける。
    """

    def ready() -> dict[str, Any]:
        found = arm.get(naming.portal(platform).app_id, CONTAINER_APPS_API)
        properties = found["properties"]
        assert properties["provisioningState"] == "Succeeded"
        assert properties["latestReadyRevisionName"] == properties["latestRevisionName"]
        return found

    return eventually(ready, timeout=600)


@pytest.fixture(scope="module")
def auth(arm: ArmClient, platform: Platform) -> dict[str, Any]:
    found = arm.get(f"{naming.portal(platform).app_id}/authConfigs/current", CONTAINER_APPS_API)
    return found["properties"]


@pytest.mark.req("FR-PRT-01", "FR-PRT-11")
def test_portal_is_reachable_from_the_internet_over_https_only(
    app: dict[str, Any], seed: dict[str, str]
) -> None:
    ingress = app["properties"]["configuration"]["ingress"]

    assert ingress["external"] is True
    assert ingress["allowInsecure"] is False
    # サインイン用のアプリ登録には、このホスト名を登録してある。
    assert ingress["fqdn"] == seed["portal_hostname"]


@pytest.mark.req("NFR-CST-05")
def test_portal_costs_nothing_while_unused(
    arm: ArmClient, platform: Platform, app: dict[str, Any]
) -> None:
    template = app["properties"]["template"]
    environment = arm.get(naming.portal(platform).environment_id, CONTAINER_APPS_API)

    # アクセスがなければ、0 まで縮小する。従量課金だけ。
    assert template["scale"]["minReplicas"] == 0
    assert template["scale"]["maxReplicas"] == 2
    assert app["properties"]["workloadProfileName"] == "Consumption"
    assert [
        profile["workloadProfileType"] for profile in environment["properties"]["workloadProfiles"]
    ] == ["Consumption"]
    (container,) = template["containers"]
    assert container["resources"]["cpu"] == 0.5
    assert container["resources"]["memory"] == "1Gi"
    # コンテナーの出力は保存しない（保存すると、取り込んだ量に応じて費用がかかる）。
    assert not environment["properties"].get("appLogsConfiguration", {}).get("destination")


@pytest.mark.req("NFR-SEC-01")
def test_portal_holds_no_secret_and_no_registry_credential(
    platform: Platform, app: dict[str, Any]
) -> None:
    portal = naming.portal(platform)
    configuration = app["properties"]["configuration"]
    (container,) = app["properties"]["template"]["containers"]

    assert not configuration.get("secrets")
    assert not configuration.get("registries")
    # コンテナーイメージは作らない。Microsoft が配っているものを、そのまま使う。
    assert container["image"].startswith("mcr.microsoft.com/")
    assert all("secretRef" not in variable for variable in container["env"])
    # 持つ ID は、ポータルの ID だけ。
    assert app["identity"]["type"] == "UserAssigned"
    assert [key.lower() for key in app["identity"]["userAssignedIdentities"]] == [
        portal.identity_id.lower()
    ]
    # 配布物は、ポータルのストレージから読む。
    release = next(v["value"] for v in container["env"] if v["name"] == "ALZPORTAL_RELEASE_URL")
    assert release.startswith(
        f"https://{portal.storage_account_name}.blob.core.windows.net/"
        f"{portal.releases_container_name}/"
    )


@pytest.mark.req("NFR-SEC-04")
def test_portal_storage_accepts_only_entra_id_and_cannot_be_deleted(
    arm: ArmClient, platform: Platform
) -> None:
    portal = naming.portal(platform)
    account = arm.get(portal.storage_account_id, STORAGE_API)
    properties = account["properties"]

    assert properties["allowSharedKeyAccess"] is False
    assert properties["allowBlobPublicAccess"] is False
    assert properties["minimumTlsVersion"] == "TLS1_2"
    assert account["sku"]["name"] == "Standard_ZRS"
    container = arm.get(portal.releases_container_id, STORAGE_API)
    assert container["properties"]["publicAccess"] == "None"
    assignment = arm.get(naming.portal_protection_assignment_id(platform), "2026-07-01")
    assert assignment["properties"]["enforcementMode"] == "Default"
    assert assignment["properties"]["parameters"]["storageAccountName"]["value"] == (
        portal.storage_account_name
    )


@pytest.mark.req("NFR-SEC-01")
def test_github_key_sits_in_a_vault_that_only_roles_open(
    arm: ArmClient, platform: Platform
) -> None:
    portal = naming.portal(platform)
    properties = arm.get(portal.vault_id, KEY_VAULT_API)["properties"]

    assert properties["enableRbacAuthorization"] is True
    assert properties["enablePurgeProtection"] is True
    assert properties["enableSoftDelete"] is True
    assert properties["sku"]["name"] == "standard"
    # アクセスポリシー（ロールを通さない権限）は、1 つもない。
    assert properties.get("accessPolicies", []) == []

    # ポータルに与えるロールは、取り込み、読み取り（公開の部分と札）、署名だけ。
    role = arm.get(portal.signing_role_id, "2022-04-01")["properties"]
    assert role["assignableScopes"] == [portal.resource_group_id]
    (permission,) = role["permissions"]
    assert permission["actions"] == []
    assert sorted(permission["dataActions"]) == sorted(SIGNING_ACTIONS)


@pytest.mark.req("FR-PRT-01", "NFR-SEC-01")
def test_sign_in_is_required_and_uses_no_secret(
    platform: Platform, auth: dict[str, Any], seed: dict[str, str]
) -> None:
    provider = auth["identityProviders"]["azureActiveDirectory"]

    assert auth["platform"]["enabled"] is True
    assert auth["globalValidation"]["unauthenticatedClientAction"] == "RedirectToLoginPage"
    assert auth["httpSettings"]["requireHttps"] is True
    # このテナントの人だけ。シークレットは持たない。
    assert provider["registration"]["clientId"] == seed["portal_client_id"]
    assert provider["registration"]["openIdIssuer"] == (
        f"https://login.microsoftonline.com/{platform.tenant_id}/v2.0"
    )
    assert not provider["registration"].get("clientSecretSettingName")
    # 受け付けるトークンは、ポータル自身のサインインと、読み取り専用の CI 用の ID のものだけ。
    policy = provider["validation"]["defaultAuthorizationPolicy"]
    assert sorted(policy["allowedApplications"]) == sorted(
        [seed["portal_client_id"], seed["plan_client_id"]]
    )
    assert provider["validation"]["allowedAudiences"] == [seed["portal_client_id"]]


@pytest.mark.req("FR-PRT-01", "NFR-SEC-01")
def test_requests_without_sign_in_never_reach_the_app(
    app: dict[str, Any], seed: dict[str, str], eventually: Callable[..., Any]
) -> None:
    """サインインしていないリクエストは、サインイン画面へ送られる。ヘッダーを偽っても同じ。

    新しいリビジョンが動き出してから確かめる（`app`）。
    """
    forged = base64.b64encode(
        json.dumps(
            {
                "auth_typ": "aad",
                "claims": [
                    {"typ": "oid", "val": "00000000-0000-4000-8000-000000000000"},
                    {"typ": "roles", "val": "admin"},
                ],
            }
        ).encode()
    ).decode()
    with httpx.Client(base_url=f"https://{seed['portal_hostname']}", timeout=120) as http:

        def check() -> None:
            for path in ("/", "/api/session", "/docs/GUIDE-001"):
                for headers in ({}, {"X-MS-CLIENT-PRINCIPAL": forged}):
                    try:
                        response = http.get(path, headers=headers)
                    except httpx.TransportError as error:
                        # 0 から起動している間は、応答が間に合わないことがある。
                        raise AssertionError(f"{path}: {error!r}") from error
                    assert response.status_code in (302, 401), (path, headers, response.status_code)
                    if response.status_code == 302:
                        assert response.headers["location"].startswith(
                            "https://login.microsoftonline.com/"
                        )

        # リビジョンを切り替えた直後は、レプリカが入れ替わるまで、応答が安定しないことがある。
        eventually(check)
