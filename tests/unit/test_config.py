from __future__ import annotations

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
