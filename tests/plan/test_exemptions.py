"""ポリシーの適用除外が、決めた形に収まっていること。"""

from __future__ import annotations

import pytest

from alzkit import plan


@pytest.mark.req("FR-GOV-04")
def test_exemptions_always_expire(changes: list[plan.Change]) -> None:
    """作る適用除外に、必ず期限があること。"""
    found = plan.exemptions_without_expiry(changes)

    assert not found, "期限のない適用除外を作ろうとしています:\n" + "\n".join(
        f"  {address}" for address in found
    )
