from __future__ import annotations

import datetime

import pytest

from alzkit import plan


@pytest.mark.req("NFR-OPS-03")
def test_protected_resources_are_not_destroyed(
    changes: list[plan.Change],
    allowlist: list[plan.Allowance],
    destroying: bool,
    removing: bool,
    instance: str | None,
    toggles: dict,
) -> None:
    """作り直すと影響が大きいリソースが、許可なく削除・作り直しにならないこと。"""
    if destroying:
        pytest.skip("基盤の削除では、すべてを削除する")
    if removing:
        pytest.skip("定義で、払い出しの取り消し（removed: true）を指定している")
    found = plan.unexpected_destroys(changes, allowlist, datetime.date.today(), instance, toggles)

    assert not found, (
        "許可のない削除・作り直しがあります。払い出しを取り消すなら、定義のファイルを消さずに "
        "removed: true を書いてください。そのほかの意図した変更は、"
        "config/destroy-allowlist.yaml に期限つきで追加してください:\n"
        + "\n".join(
            f"  {change.address} ({change.arm_type}) {list(change.actions)}" for change in found
        )
    )
