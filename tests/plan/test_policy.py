"""ポリシーの割り当ての検査。"""

from __future__ import annotations

import pytest

from alzkit import plan


@pytest.mark.req("FR-GOV-02")
def test_policy_assignments_carry_no_placeholder_values(changes: list[plan.Change]) -> None:
    """ポリシーの割り当てに、ALZ ライブラリの仮の値（placeholder など）が残っていないこと。"""
    found = plan.placeholder_values(changes)

    assert not found, (
        "ライブラリの仮の値が残っています。modules/policy/settings.tf で、この基盤の値を渡すか、"
        "使われないパラメーターとして落としてください:\n"
        + "\n".join(f"  {item.address} {item.path} = {item.value}" for item in found[:20])
    )
