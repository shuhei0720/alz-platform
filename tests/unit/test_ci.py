from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import yaml

from alzkit import ci, config
from alzkit.__main__ import main
from alzkit.arm import ArmClient
from alzkit.paths import RepoPaths


class FakeCredential:
    def get_token(self, *scopes: str):
        return type("Token", (), {"token": "t", "expires_on": 2**62})()


@pytest.fixture
def platform(repo: RepoPaths) -> config.Platform:
    return config.load(repo.config)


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


@pytest.mark.req("FR-VND-07")
def test_each_landing_zone_keeps_its_own_state(platform: config.Platform) -> None:
    """払い出しのスタックの state は、払い出しごとに別のファイルにする。"""
    settings = ci.backend_config(platform, "landing-zones", "sales-portal")
    assert 'container_name = "tfstate-landing-zones"' in settings
    assert 'key = "sales-portal.tfstate"' in settings

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"resources": [{}]})

    transport = httpx.MockTransport(handler)
    assert ci.state_exists(
        platform, FakeCredential(), "landing-zones", "sales-portal", transport=transport
    )
    assert ci.deployed(
        platform, FakeCredential(), "landing-zones", "sales-portal", transport=transport
    )
    assert {request.url.path for request in seen} == {"/tfstate-landing-zones/sales-portal.tfstate"}


def _blob_store(states: dict[str, dict] | None) -> httpx.MockTransport:
    """払い出しの state を置くコンテナー。None なら、コンテナーがまだない。"""

    def handler(request: httpx.Request) -> httpx.Response:
        if states is None:
            return httpx.Response(404)
        if request.url.params.get("comp") == "list":
            assert request.url.path == "/tfstate-landing-zones"
            names = "".join(f"<Blob><Name>{name}.tfstate</Name></Blob>" for name in states)
            return httpx.Response(200, text=f"<EnumerationResults>{names}</EnumerationResults>")
        name = request.url.path.rsplit("/", 1)[-1].removesuffix(".tfstate")
        return httpx.Response(200, json=states[name])

    return httpx.MockTransport(handler)


@pytest.mark.req("FR-VND-07")
def test_pipeline_handles_defined_landing_zones_and_leftovers(platform: config.Platform) -> None:
    """定義があるものに、定義は消えたが作ったものが残っているものを足す。空の state は数えない。"""
    states = {
        "sales-portal": {"resources": [{}]},
        "removed": {"resources": [{}]},
        "cleaned-up": {"resources": []},
    }
    found = ci.landing_zones(
        platform, FakeCredential(), ["sales-portal", "new-one"], transport=_blob_store(states)
    )

    assert found == ["new-one", "removed", "sales-portal"]


def test_pipeline_lists_landing_zones_before_the_container_exists(
    platform: config.Platform,
) -> None:
    assert ci.landing_zones(platform, FakeCredential(), ["a"], transport=_blob_store(None)) == ["a"]
    assert ci.landing_zones(platform, FakeCredential(), [], transport=_blob_store(None)) == []


def test_state_exists_does_not_hide_other_failures(platform: config.Platform) -> None:
    class Credential:
        def get_token(self, *scopes: str):
            return type("Token", (), {"token": "t", "expires_on": 2**62})()

    transport = httpx.MockTransport(lambda request: httpx.Response(403))
    with pytest.raises(httpx.HTTPStatusError):
        ci.state_exists(platform, Credential(), "policy", transport=transport)


MAIN = "refs/heads/main"


def _never() -> bool:
    raise AssertionError("基盤がデプロイ済みかは、マージと定期実行のときだけ問い合わせる")


@pytest.mark.req("FR-CICD-02", "FR-CICD-03", "FR-CICD-05", "FR-CICD-06")
@pytest.mark.parametrize(
    ("event", "ref", "action", "confirm", "deployed", "expected"),
    [
        ("pull_request", "refs/pull/1/merge", "", "", None, "plan"),
        # マージでは、基盤がデプロイ済みのときだけ変える。足したスタックも、そのとき入る。
        ("push", MAIN, "", "", True, "apply"),
        ("push", MAIN, "", "", False, "plan"),
        # 毎日の定期実行も同じ。手で変えたものを、設定どおりに戻す。
        ("schedule", MAIN, "", "", True, "apply"),
        ("schedule", MAIN, "", "", False, "plan"),
        ("workflow_dispatch", MAIN, "plan", "", None, "plan"),
        ("workflow_dispatch", MAIN, "deploy", "", None, "apply"),
        ("workflow_dispatch", MAIN, "destroy", "alz", None, "destroy"),
        ("workflow_dispatch", "refs/heads/feature", "plan", "", None, "plan"),
    ],
)
def test_landing_zone_mode(
    platform: config.Platform,
    event: str,
    ref: str,
    action: str,
    confirm: str,
    deployed: bool | None,
    expected: str,
) -> None:
    mode = ci.landing_zone_mode(
        platform,
        event=event,
        ref=ref,
        action=action,
        confirm=confirm,
        deployed=_never if deployed is None else lambda: deployed,
    )

    assert mode == expected


@pytest.mark.req("FR-CICD-03")
@pytest.mark.parametrize(
    ("status", "state", "expected"),
    [
        (200, {"resources": [{"type": "azapi_resource"}]}, True),
        # 削除の後は、空の state が残る。
        (200, {"resources": []}, False),
        (404, None, False),
    ],
)
def test_deployed_means_the_state_holds_resources(
    platform: config.Platform, status: int, state: dict | None, expected: bool
) -> None:
    class Credential:
        def get_token(self, *scopes: str):
            return type("Token", (), {"token": "t", "expires_on": 2**62})()

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=state)

    transport = httpx.MockTransport(handler)
    assert ci.deployed(platform, Credential(), "management-groups", transport=transport) is expected
    assert (seen[0].method, seen[0].url.path) == (
        "GET",
        "/tfstate-management-groups/terraform.tfstate",
    )


@pytest.mark.req("FR-CICD-06", "FR-IAM-05")
@pytest.mark.parametrize(
    ("ref", "action", "confirm"),
    [
        # 削除は、確認の入力が最上位の管理グループ ID と合っているときだけ。
        (MAIN, "destroy", ""),
        (MAIN, "destroy", "yes"),
        (MAIN, "destroy", "alz-canary"),
        # デプロイと削除は main からだけ。
        ("refs/heads/feature", "deploy", ""),
        ("refs/heads/feature", "destroy", "alz"),
    ],
)
def test_landing_zone_mode_refuses_unsafe_requests(
    platform: config.Platform, ref: str, action: str, confirm: str
) -> None:
    with pytest.raises(ci.Refused):
        ci.landing_zone_mode(
            platform,
            event="workflow_dispatch",
            ref=ref,
            action=action,
            confirm=confirm,
            deployed=_never,
        )


def test_landing_zone_mode_command_reports_a_refusal(
    repo: RepoPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = ["--root", str(repo.root), "ci", "landing-zone-mode", "--ref", MAIN]

    assert main([*arguments, "--event", "pull_request"]) == 0
    assert capsys.readouterr().out.splitlines() == ["mode=plan"]

    assert main([*arguments, "--event", "workflow_dispatch", "--action", "destroy"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "::error::" in captured.err


def _workflow(repo: RepoPaths, name: str) -> dict:
    return yaml.safe_load((repo.root / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _chain(jobs: dict, names: set[str]) -> list[str]:
    """`needs` をたどって、ジョブを実行される順に並べる。枝分かれしていれば失敗する。"""
    order: list[str] = []
    remaining = set(names)
    while remaining:
        ready = [
            name for name in sorted(remaining) if not (set(_needs(jobs[name])) & names) - set(order)
        ]
        assert len(ready) == 1, f"順序が 1 通りに決まりません: {ready}"
        order.append(ready[0])
        remaining.remove(ready[0])
    return order


def _needs(job: dict) -> list[str]:
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


@pytest.mark.req("FR-CICD-06", "FR-IAM-03")
def test_landing_zone_workflow_follows_the_stack_list(repo: RepoPaths) -> None:
    """基盤のワークフローが、config/stacks.yaml の順にデプロイし、逆順に削除すること。

    スタックごとの ID も、一覧と同じであること。
    """
    stacks = [stack for stack in config.load_stacks(repo.config) if stack.layer == "landing-zone"]
    jobs = _workflow(repo, "landing-zone.yaml")["jobs"]
    calls = {
        name: job
        for name, job in jobs.items()
        if str(job.get("uses", "")).endswith("/terraform.yaml")
    }
    deploy = {name for name, job in calls.items() if job["with"]["mode"] != "destroy"}
    destroy = set(calls) - deploy

    def described(order: list[str]) -> list[tuple[str, str]]:
        return [(calls[name]["with"]["stack"], calls[name]["with"]["identity"]) for name in order]

    expected = [(stack.name, stack.identity) for stack in stacks]
    assert described(_chain(jobs, deploy)) == expected
    assert described(_chain(jobs, destroy)) == expected[::-1]

    for name in deploy:
        assert "!= 'destroy'" in jobs[name]["if"], name
    for name in destroy:
        assert "== 'destroy'" in jobs[name]["if"], name
    # 削除の最後に、残っているものがないことを確かめる。
    last = _chain(jobs, destroy)[-1]
    assert last in _needs(jobs["verify-destroyed"])


@pytest.mark.req("FR-CICD-06")
def test_control_plane_workflow_never_destroys(repo: RepoPaths) -> None:
    """常設部分のワークフローは、常設部分のスタックだけを扱い、削除しないこと。"""
    control = {
        stack.name for stack in config.load_stacks(repo.config) if stack.layer == "control-plane"
    }
    jobs = _workflow(repo, "control-plane.yaml")["jobs"]
    called = {job["with"]["stack"] for job in jobs.values() if "uses" in job}

    assert called == control
    assert all("destroy" not in str(job["with"]["mode"]) for job in jobs.values() if "uses" in job)


@pytest.mark.req("FR-CICD-05", "NFR-OPS-08")
@pytest.mark.parametrize("name", ["landing-zone.yaml", "control-plane.yaml"])
def test_scheduled_runs_report_every_stack(repo: RepoPaths, name: str) -> None:
    """毎日動き、デプロイのジョブすべての結果を、報告のジョブが受け取ること。"""
    workflow = _workflow(repo, name)
    jobs = workflow["jobs"]
    deploy = {
        job_name
        for job_name, job in jobs.items()
        if "uses" in job and "destroy" not in str(job["with"]["mode"])
    }

    # YAML は、キーの on を真偽値の True として読む。
    assert "schedule" in workflow[True]
    assert set(_needs(jobs["report"])) == deploy
    assert jobs["report"]["if"].startswith("always()")
