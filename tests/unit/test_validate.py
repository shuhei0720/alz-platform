from __future__ import annotations

from collections.abc import Callable

import pytest
import yaml

from alzkit.paths import RepoPaths
from alzkit.problems import has_errors
from alzkit.validate import is_placeholder_email, validate_config

REAL_IDS = {
    "management": "22222222-2222-2222-2222-222222222222",
    "connectivity": "33333333-3333-3333-3333-333333333333",
    "security": "55555555-5555-5555-5555-555555555555",
}
IDENTITY_ID = "44444444-4444-4444-4444-444444444444"
CONTROL_PLANE_ID = "66666666-6666-6666-6666-666666666666"


def _fill_real_values(data: dict) -> None:
    data["tenant_id"] = "11111111-1111-1111-1111-111111111111"
    data["subscriptions"] = dict(REAL_IDS)
    data["control_plane"] = {"subscription_id": CONTROL_PLANE_ID}
    data["contacts"] = {"security": ["sec@contoso.co.jp"], "platform_alerts": ["ops@contoso.co.jp"]}


def _fill_placeholders(data: dict) -> None:
    zero = "00000000-0000-0000-0000-000000000000"
    data["tenant_id"] = zero
    data["subscriptions"] = dict.fromkeys(REAL_IDS, zero)
    data["control_plane"] = {"subscription_id": zero}
    data["contacts"] = {
        "security": ["security@example.invalid"],
        "platform_alerts": ["platform@example.invalid"],
    }


def _messages(paths: RepoPaths, *, strict: bool = False) -> list[str]:
    return [str(problem) for problem in validate_config(paths, strict=strict)]


@pytest.mark.req("NFR-MNT-03")
def test_repository_config_passes_strict(repo: RepoPaths) -> None:
    """リポジトリの設定に、誤りも仮の値も残っていないこと。"""
    assert [str(problem) for problem in validate_config(repo, strict=True)] == []


@pytest.mark.req("FR-MGT-03")
def test_placeholders_are_warnings_by_default_and_errors_when_strict(
    scratch_repo: RepoPaths, edit_platform
) -> None:
    edit_platform(_fill_placeholders)
    relaxed = validate_config(scratch_repo)
    strict = validate_config(scratch_repo, strict=True)

    assert relaxed and not has_errors(relaxed)
    assert has_errors(strict)
    assert {problem.location for problem in strict} == {
        "/tenant_id",
        "/subscriptions/management",
        "/subscriptions/connectivity",
        "/subscriptions/security",
        "/control_plane/subscription_id",
        "/contacts/security/0",
        "/contacts/platform_alerts/0",
    }


def test_real_values_pass_strict(scratch_repo: RepoPaths, edit_platform) -> None:
    edit_platform(_fill_real_values)
    assert validate_config(scratch_repo, strict=True) == []


def test_exactly_one_primary_region(scratch_repo: RepoPaths, edit_platform) -> None:
    edit_platform(lambda data: data["regions"]["japanwest"].update(role="primary"))
    assert any("ちょうど 1 つ" in message for message in _messages(scratch_repo))

    edit_platform(
        lambda data: [region.update(role="secondary") for region in data["regions"].values()]
    )
    assert any("ちょうど 1 つ" in message for message in _messages(scratch_repo))


def test_region_short_names_are_unique(scratch_repo: RepoPaths, edit_platform) -> None:
    edit_platform(lambda data: data["regions"]["japanwest"].update(short_name="jpe"))
    assert any("short_name 'jpe' が重複" in message for message in _messages(scratch_repo))


@pytest.mark.req("FR-NET-02")
@pytest.mark.parametrize(
    ("address_space", "expected"),
    [
        ("10.10.128.0/17", "japaneast の範囲と重なっています"),
        ("20.0.0.0/16", "プライベートアドレスの /8〜/20"),
        ("10.20.0.0/24", "プライベートアドレスの /8〜/20"),
        ("10.20.0.1/16", "CIDR として読めません"),
    ],
)
def test_region_address_spaces_are_private_large_enough_and_distinct(
    scratch_repo: RepoPaths, edit_platform, address_space: str, expected: str
) -> None:
    edit_platform(lambda data: data["regions"]["japanwest"].update(address_space=address_space))
    assert any(expected in message for message in _messages(scratch_repo))


def test_subscription_ids_are_distinct(scratch_repo: RepoPaths, edit_platform) -> None:
    def duplicate(data: dict) -> None:
        _fill_real_values(data)
        data["subscriptions"]["security"] = REAL_IDS["management"]

    edit_platform(duplicate)
    assert any("複数の用途" in message for message in _messages(scratch_repo))


def test_control_plane_subscription_is_not_a_platform_subscription(
    scratch_repo: RepoPaths, edit_platform
) -> None:
    """常設部分は基盤の外に置く。基盤のサブスクリプションと兼用しない。"""

    def reuse(data: dict) -> None:
        _fill_real_values(data)
        data["control_plane"]["subscription_id"] = REAL_IDS["management"]

    edit_platform(reuse)
    assert any("複数の用途" in message for message in _messages(scratch_repo))


def _edit_profile(repo: RepoPaths, change: Callable[[dict], None]) -> None:
    path = repo.config / "profiles" / "free.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data["toggles"])
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def test_profile_must_set_every_toggle(scratch_repo: RepoPaths) -> None:
    _edit_profile(scratch_repo, lambda toggles: toggles.pop("firewall"))
    assert any("'firewall' の値がありません" in message for message in _messages(scratch_repo))


def test_selected_profile_file_must_exist(scratch_repo: RepoPaths) -> None:
    (scratch_repo.config / "profiles" / "free.yaml").unlink()
    assert any("free.yaml がありません" in message for message in _messages(scratch_repo))


def test_broken_profile_is_reported_even_if_not_selected(scratch_repo: RepoPaths) -> None:
    path = scratch_repo.config / "profiles" / "production.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("firewall: true", "firewall: maybe"),
        encoding="utf-8",
    )

    problems = validate_config(scratch_repo)

    assert has_errors(problems)
    assert problems[0].source == "config/profiles/production.yaml"


def test_missing_platform_file(scratch_repo: RepoPaths) -> None:
    (scratch_repo.config / "platform.yaml").unlink()
    assert has_errors(validate_config(scratch_repo))


@pytest.mark.parametrize(
    ("email", "expected"),
    [
        ("a@example.com", True),
        ("a@mail.example.org", True),
        ("a@example.invalid", True),
        ("a@corp.test", True),
        ("a@contoso.co.jp", False),
        ("a@examplecorp.com", False),
    ],
)
def test_placeholder_email(email: str, expected: bool) -> None:
    assert is_placeholder_email(email) is expected


def test_stacks_must_be_unique_and_never_apply_with_the_plan_identity(
    scratch_repo: RepoPaths,
) -> None:
    path = scratch_repo.config / "stacks.yaml"
    path.write_text(
        "stacks:\n"
        "  - name: policy\n    identity: governance\n    layer: landing-zone\n"
        "    resource_types: [Microsoft.X/y]\n"
        "  - name: policy\n    identity: plan\n    layer: landing-zone\n"
        "    resource_types: [Microsoft.X/y]\n",
        encoding="utf-8",
    )

    messages = [problem.message for problem in validate_config(scratch_repo)]

    assert any("重複" in message for message in messages)
    assert any("plan は apply 用の ID に使えません" in message for message in messages)


def test_policy_roles_must_be_unique(scratch_repo: RepoPaths) -> None:
    path = scratch_repo.config / "policy-roles.yaml"
    role = "  - {id: acdd72a7-3385-48ef-bd42-f606fba81ae7, name: Reader}\n"
    path.write_text(f"roles:\n{role}{role}", encoding="utf-8")

    assert any("重複" in problem.message for problem in validate_config(scratch_repo))


def test_seed_file_is_validated_when_present(scratch_repo: RepoPaths) -> None:
    (scratch_repo.config / "seed.yaml").write_text("plan_client_id: nope\n", encoding="utf-8")

    assert has_errors(validate_config(scratch_repo))


def _edit_hierarchy(paths: RepoPaths, change) -> None:
    path = paths.config / "management-groups.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data["management_groups"])
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def _extra(name: str, parent: str | None = None) -> dict:
    group = {"name": name, "display_name": name, "archetypes": ["sandbox"]}
    return group if parent is None else {**group, "parent": parent}


def test_management_group_names_are_unique(scratch_repo: RepoPaths) -> None:
    _edit_hierarchy(scratch_repo, lambda groups: groups.append(_extra("corp")))
    assert any("名前 'corp' が重複" in message for message in _messages(scratch_repo))


def test_management_group_parent_comes_first(scratch_repo: RepoPaths) -> None:
    _edit_hierarchy(scratch_repo, lambda groups: groups.insert(0, _extra("early", "platform")))
    assert any("親 'platform' が、これより前にありません" in m for m in _messages(scratch_repo))

    _edit_hierarchy(scratch_repo, lambda groups: groups.__setitem__(0, _extra("early", "nowhere")))
    assert any("親 'nowhere' が、これより前にありません" in m for m in _messages(scratch_repo))


def test_management_group_depth_is_limited(scratch_repo: RepoPaths) -> None:
    def deepen(groups: list) -> None:
        groups.append(_extra("teama", "corp"))

    _edit_hierarchy(scratch_repo, deepen)

    messages = _messages(scratch_repo)
    assert sum("階層が深すぎます" in message for message in messages) == 1


@pytest.mark.req("FR-GOV-01")
def test_every_platform_subscription_is_placed_exactly_once(scratch_repo: RepoPaths) -> None:
    def misplace(groups: list) -> None:
        for group in groups:
            if group["name"] == "security":
                group["subscriptions"] = []
            if group["name"] == "identity":
                group["subscriptions"] = ["identity", "management"]

    _edit_hierarchy(scratch_repo, misplace)

    messages = _messages(scratch_repo)
    assert any("'security'" in m and "現在 0 個" in m for m in messages)
    assert any("'management'" in m and "現在 2 個" in m for m in messages)
    # 設定にないサブスクリプションは置けない。
    assert any("'identity'" in m and "config/platform.yaml にありません" in m for m in messages)


@pytest.mark.req("FR-GOV-01", "NFR-CST-06")
def test_identity_subscription_is_optional_but_needs_a_place_and_a_budget(
    scratch_repo: RepoPaths, edit_platform
) -> None:
    """ID 用サブスクリプションは省略できる。使うなら、置く管理グループと予算を書く。"""
    assert not has_errors(validate_config(scratch_repo))

    edit_platform(lambda data: data["subscriptions"].update(identity=IDENTITY_ID))
    messages = _messages(scratch_repo)
    assert any("'identity'" in m and "現在 0 個" in m for m in messages)
    assert any("/budgets/identity" in m for m in messages)

    edit_platform(lambda data: data["budgets"].update(identity=1000))

    def place(groups: list) -> None:
        for group in groups:
            if group["name"] == "identity":
                group["subscriptions"] = ["identity"]

    _edit_hierarchy(scratch_repo, place)
    assert not has_errors(validate_config(scratch_repo))


def test_generated_library_must_match_the_hierarchy(scratch_repo: RepoPaths) -> None:
    """階層を変えたのに lib/ を作り直していなければ、検証が失敗すること。"""
    _edit_hierarchy(scratch_repo, lambda groups: groups.append(_extra("extra")))

    problems = validate_config(scratch_repo)

    assert has_errors(problems)
    assert all(problem.source.startswith("lib/architecture_definitions/") for problem in problems)


def test_log_replication_excludes_vm_insights(scratch_repo: RepoPaths) -> None:
    _edit_profile(
        scratch_repo, lambda toggles: toggles.update(log_replication=True, vm_insights=True)
    )
    assert any("併用できません" in message for message in _messages(scratch_repo))

    _edit_profile(scratch_repo, lambda toggles: toggles.update(vm_insights=False))
    assert not any("併用できません" in message for message in _messages(scratch_repo))


def test_policy_gates_use_existing_toggles(scratch_repo: RepoPaths) -> None:
    path = scratch_repo.config / "policy.yaml"
    path.write_text(
        "gated_assignments:\n"
        "  - {toggle: nothing, reason: x, assignments: [A]}\n"
        "  - {toggle: vm_backup, reason: x, assignments: [A]}\n",
        encoding="utf-8",
    )

    messages = _messages(scratch_repo)

    assert any("切り替え項目 'nothing' はありません" in message for message in messages)
    assert any("割り当て A が重複" in message for message in messages)
