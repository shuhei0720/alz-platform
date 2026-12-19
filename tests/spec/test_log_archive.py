"""log-archive スタックの仕様。不変ストレージへのログの書き出し先（ADR-0042）。

uv run pytest tests/spec/test_log_archive.py --live

書き出し先は、基盤を削除しても残す（config/stacks.yaml の kept）。削除の後も残っていることは、
test_destroyed.py が確かめる。
"""

from __future__ import annotations

from typing import Any

import pytest

from alzkit import naming
from alzkit.arm import ArmClient
from alzkit.config import Platform

RESOURCE_GROUP_API = "2025-04-01"


@pytest.fixture(scope="module")
def resources(platform: Platform) -> dict[str, Any]:
    return naming.platform_resources(platform)


@pytest.mark.req("FR-MGT-02", "FR-GOV-06")
def test_archive_group_sits_in_the_management_subscription(
    arm: ArmClient, platform: Platform, resources: dict[str, Any]
) -> None:
    group = arm.get(resources["log_archive_resource_group_id"], RESOURCE_GROUP_API)
    management = f"/subscriptions/{platform.subscriptions['management']}/"

    assert group["id"].lower().startswith(management.lower())
    assert group["location"] == platform.primary_region.name
    assert platform.tags.items() <= group.get("tags", {}).items()
