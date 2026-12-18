from __future__ import annotations

import dataclasses

import pytest

from alzkit import config
from alzkit.paths import RepoPaths

KEYS = config.ToggleKeys(
    all=("firewall", "firewall_sku", "ddos_protection"), regional=("firewall", "firewall_sku")
)
PROFILE = {"toggles": {"firewall": False, "firewall_sku": "Standard", "ddos_protection": "none"}}


def _platform(**overrides: object) -> dict:
    return {
        "root_id": "alz",
        "root_display_name": "ALZ",
        "tenant_id": "t",
        "profile": "free",
        "subscriptions": {"management": "m"},
        "control_plane": {"subscription_id": "c"},
        "github": {"owner": "o", "owner_id": 1, "repository": "r", "repository_id": 2},
        "regions": {
            "japaneast": {"role": "primary", "short_name": "jpe"},
            "japanwest": {"role": "secondary", "short_name": "jpw"},
        },
        "budgets": {"management": 1000},
        "contacts": {"security": ["a@b.jp"]},
        "tags": {"deployed_by": "terraform"},
        **overrides,
    }


def test_profile_defaults_are_used_without_overrides() -> None:
    resolved = config.resolve(_platform(), PROFILE, KEYS)

    assert resolved.toggles == PROFILE["toggles"]
    assert resolved.regions["japaneast"].toggles == {"firewall": False, "firewall_sku": "Standard"}


@pytest.mark.req("NFR-CST-03")
def test_overrides_apply_in_order_profile_global_region() -> None:
    platform = _platform(toggle_overrides={"firewall": True, "ddos_protection": "ip"})
    platform["regions"]["japaneast"]["toggle_overrides"] = {"firewall": False}
    platform["regions"]["japanwest"]["toggle_overrides"] = {"firewall_sku": "Premium"}

    resolved = config.resolve(platform, PROFILE, KEYS)

    assert resolved.toggles == {
        "firewall": True,
        "firewall_sku": "Standard",
        "ddos_protection": "ip",
    }
    assert resolved.regions["japaneast"].toggles == {"firewall": False, "firewall_sku": "Standard"}
    assert resolved.regions["japanwest"].toggles == {"firewall": True, "firewall_sku": "Premium"}


def test_is_enabled_reads_region_value_for_regional_toggles() -> None:
    platform = _platform()
    platform["regions"]["japanwest"]["toggle_overrides"] = {"firewall": True}
    resolved = config.resolve(platform, PROFILE, KEYS)

    assert not resolved.is_enabled("firewall")
    assert not resolved.is_enabled("firewall", resolved.regions["japaneast"])
    assert resolved.is_enabled("firewall", resolved.regions["japanwest"])
    assert [region.name for region in resolved.enabled_regions("firewall")] == ["japanwest"]


def test_choice_toggle_is_enabled_unless_none() -> None:
    assert not config.resolve(_platform(), PROFILE, KEYS).is_enabled("ddos_protection")
    with_ddos = config.resolve(_platform(toggle_overrides={"ddos_protection": "ip"}), PROFILE, KEYS)
    assert with_ddos.is_enabled("ddos_protection")
    # リージョン単位でない項目は、リージョンを渡しても全体の値を見る。
    assert with_ddos.is_enabled("ddos_protection", with_ddos.regions["japaneast"])


def test_primary_region() -> None:
    assert config.resolve(_platform(), PROFILE, KEYS).primary_region.name == "japaneast"


def test_repository_config_loads(repo: RepoPaths) -> None:
    platform = config.load(repo.config, repo.schemas)

    assert platform.root_id == "alz"
    assert platform.primary_region.name == "japaneast"
    assert set(platform.subscriptions) == {"management", "connectivity", "identity", "security"}
    assert platform.control_plane_subscription_id not in platform.subscriptions.values()
    assert set(platform.toggles) == set(config.read_toggle_keys(repo.schemas).all)


def _hierarchy(*groups: dict) -> dict:
    return {"root": {"archetypes": ["root"]}, "management_groups": list(groups)}


def _group(name: str, parent: str | None = None, **extra: object) -> dict:
    item = {"name": name, "display_name": name.title(), "archetypes": [name], **extra}
    return item if parent is None else {**item, "parent": parent}


def test_hierarchy_depth_follows_parents() -> None:
    hierarchy = config.resolve_hierarchy(
        _hierarchy(
            _group("platform"),
            _group("management", "platform", subscriptions=["management"]),
            _group("deep", "management"),
            # 親が後ろにある（または、ない）ものは、深さを決められない。
            _group("orphan", "later"),
            _group("later"),
        )
    )

    assert {group.name: group.level for group in hierarchy.groups} == {
        "platform": 1,
        "management": 2,
        "deep": 3,
        "orphan": 0,
        "later": 1,
    }
    assert hierarchy.root_archetypes == ("root",)
    assert hierarchy.group("management").subscriptions == ("management",)
    assert hierarchy.group("platform").subscriptions == ()


@pytest.mark.req("FR-GOV-01", "FR-GOV-09")
def test_repository_hierarchy_follows_the_alz_architecture(repo: RepoPaths) -> None:
    """ALZ の現行アーキテクチャどおりの階層で、AI 専用の管理グループを持たないこと。"""
    hierarchy = config.load_hierarchy(repo.config)

    assert {group.name: group.parent for group in hierarchy.groups} == {
        "platform": None,
        "management": "platform",
        "connectivity": "platform",
        "identity": "platform",
        "security": "platform",
        "landingzones": None,
        "corp": "landingzones",
        "online": "landingzones",
        "sandbox": None,
        "decommissioned": None,
    }
    # 基盤用サブスクリプションは、同じ名前の管理グループに置く。
    assert {
        group.name: group.subscriptions for group in hierarchy.groups if group.subscriptions
    } == {name: (name,) for name in ("management", "connectivity", "identity", "security")}


@pytest.mark.req("NFR-CST-01")
def test_costly_policies_are_assigned_only_when_their_toggle_is_on(repo: RepoPaths) -> None:
    """費用のかかる機能を自動で有効にするポリシーは、切り替え項目が有効なときだけ割り当てること。"""
    gates = config.load_policy_gates(repo.config)
    platform = config.load(repo.config, repo.schemas)

    def excluded(**toggles: object) -> list[str]:
        changed = dataclasses.replace(platform, toggles={**platform.toggles, **toggles})
        return config.excluded_policy_assignments(changed, gates)

    everything = sorted(name for gate in gates for name in gate.assignments)
    off = {
        "defender_paid_plans": False,
        "ddos_protection": "none",
        "vm_insights": False,
        "change_tracking": False,
        "vm_backup": False,
        "resource_logs_all": False,
    }
    on = {**dict.fromkeys(off, True), "ddos_protection": "network"}
    # 監査の種類だけを集める割り当ては、すべての種類を集めないときの代わり。
    audit_only = "Deploy-Diag-LogsAudit"

    assert excluded(**off) == [name for name in everything if name != audit_only]
    assert excluded(**on) == [audit_only]
    # 選択式の項目は、指定した値のときだけ割り当てる。
    assert excluded(**{**on, "ddos_protection": "ip"}) == [audit_only, "Enable-DDoS-VNET"]
    assert "Deploy-VM-Backup" in excluded(**{**on, "vm_backup": False})


@pytest.mark.req("FR-MGT-07")
def test_repository_logging_alerts_before_the_daily_cap_is_reached(repo: RepoPaths) -> None:
    logging = config.load_logging(repo.config)

    assert 0 < logging.daily_cap_alert_gb < logging.daily_cap_gb
    # 取り込み料金に含まれる保持の範囲を超えない（費用を増やさない）。
    assert logging.retention_days == 30
    assert all(days > logging.retention_days for days in logging.long_term_retention.values())


@pytest.mark.req("NFR-CST-06")
def test_every_platform_subscription_has_a_budget(repo: RepoPaths) -> None:
    platform = config.load(repo.config, repo.schemas)

    assert set(platform.budgets) == set(platform.subscriptions)


def test_stacks_register_only_the_resource_providers_they_declare(repo: RepoPaths) -> None:
    stacks = {stack.name: stack for stack in config.load_stacks(repo.config)}

    assert stacks["policy-canary"].resource_providers == ()
    assert stacks["policy"].resource_providers == ("Microsoft.PolicyInsights",)
    assert "Microsoft.OperationalInsights" in stacks["management"].resource_providers
