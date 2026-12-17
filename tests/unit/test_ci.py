from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from alzkit import ci, config
from alzkit.__main__ import main
from alzkit.arm import ArmClient
from alzkit.paths import RepoPaths


@pytest.fixture
def platform(repo: RepoPaths) -> config.Platform:
    return config.load(repo.config, repo.schemas)


@pytest.mark.req("NFR-SEC-01", "FR-IAM-01")
def test_sign_in_environment_uses_oidc_and_carries_no_secret(platform: config.Platform) -> None:
    environment = ci.environment(platform, "11111111-1111-1111-1111-111111111111")

    assert environment["ARM_USE_OIDC"] == "true"
    assert environment["ARM_USE_AZUREAD"] == "true"
    assert environment["ARM_CLIENT_ID"] == environment["AZURE_CLIENT_ID"]
    assert environment["ARM_TENANT_ID"] == platform.tenant_id
    assert environment["ARM_SUBSCRIPTION_ID"] == platform.control_plane_subscription_id
    assert not [key for key in environment if "SECRET" in key or "PASSWORD" in key]


def test_backend_config_points_at_the_stack_container(platform: config.Platform) -> None:
    text = ci.backend_config(platform, "policy")

    assert 'container_name = "tfstate-policy"' in text
    assert 'key = "terraform.tfstate"' in text
    assert 'storage_account_name = "stalztf' in text
    # アクセスキーや SAS は渡さない。
    assert "access_key" not in text and "sas_token" not in text


def test_client_id_is_looked_up_by_the_naming_convention(platform: config.Platform) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"properties": {"clientId": "client"}})

    class Credential:
        def get_token(self, *scopes: str):
            return type("Token", (), {"token": "t", "expires_on": 2**62})()

    with ArmClient(Credential(), transport=httpx.MockTransport(handler)) as arm:
        assert ci.lookup_client_id(platform, arm, "governance") == "client"
    assert seen[0].endswith("/userAssignedIdentities/id-alz-cicd-governance")


def test_env_command_fails_clearly_before_seeding(
    scratch_repo: RepoPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    (scratch_repo.config / "seed.yaml").unlink(missing_ok=True)

    assert main(["--root", str(scratch_repo.root), "ci", "env"]) == 1
    assert "種まき" in capsys.readouterr().err


def test_env_command_prints_key_value_lines(
    scratch_repo: RepoPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    Path(scratch_repo.config / "seed.yaml").write_text(
        'plan_client_id: "11111111-1111-1111-1111-111111111111"\n', encoding="utf-8"
    )

    assert main(["--root", str(scratch_repo.root), "ci", "env"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "ARM_CLIENT_ID=11111111-1111-1111-1111-111111111111" in lines
    assert all("=" in line for line in lines)


@pytest.mark.parametrize(("status", "expected"), [(200, True), (404, False)])
def test_state_exists_asks_the_blob_endpoint_with_an_entra_token(
    platform: config.Platform, status: int, expected: bool
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status)

    class Credential:
        def get_token(self, *scopes: str):
            assert scopes == ("https://storage.azure.com/.default",)
            return type("Token", (), {"token": "storage-token", "expires_on": 2**62})()

    transport = httpx.MockTransport(handler)
    assert ci.state_exists(platform, Credential(), "policy", transport=transport) is expected

    request = seen[0]
    assert request.method == "HEAD"
    assert request.url.host.endswith(".blob.core.windows.net")
    assert request.url.path == "/tfstate-policy/terraform.tfstate"
    assert request.headers["Authorization"] == "Bearer storage-token"


def test_state_exists_does_not_hide_other_failures(platform: config.Platform) -> None:
    class Credential:
        def get_token(self, *scopes: str):
            return type("Token", (), {"token": "t", "expires_on": 2**62})()

    transport = httpx.MockTransport(lambda request: httpx.Response(403))
    with pytest.raises(httpx.HTTPStatusError):
        ci.state_exists(platform, Credential(), "policy", transport=transport)
