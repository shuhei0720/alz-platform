"""本番の階層のポリシーの仕様。"""

from __future__ import annotations

from typing import Any

import pytest
from policy_checks import PolicySpec, comparable, list_assigned

from alzkit.arm import ArmClient


class TestPolicy(PolicySpec):
    hierarchy_key = "root"


@pytest.mark.req("FR-GOV-03")
def test_real_hierarchy_carries_what_was_verified_on_the_canary(
    arm: ArmClient, hierarchies: dict[str, dict[str, Any]]
) -> None:
    """本番の階層の割り当てが、検証用の階層で確かめたものと同じであること。"""
    live = {
        key: {
            item.key: comparable(item, hierarchy["top_id"])
            for item in list_assigned(arm, hierarchy)
        }
        for key, hierarchy in hierarchies.items()
    }

    assert sorted(live["root"]) == sorted(live["canary"])
    different = [key for key in live["root"] if live["root"][key] != live["canary"][key]]
    assert different == []
