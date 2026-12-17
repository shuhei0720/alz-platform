from __future__ import annotations

import datetime
import json
from pathlib import Path

from alzkit import plan

TODAY = datetime.date(2026, 12, 17)


def _change(
    address: str, actions: list[str], arm_type: str | None, terraform_type: str = "azapi_resource"
) -> dict:
    state = {"type": f"{arm_type}@2024-05-01", "name": "x"} if arm_type else {"triggers": {}}
    return {
        "address": address,
        "type": terraform_type,
        "change": {
            "actions": actions,
            "before": None if actions == ["create"] else state,
            "after": None if actions == ["delete"] else state,
        },
    }


PLAN = {
    "resource_changes": [
        _change("azapi_resource.vnet", ["delete", "create"], "Microsoft.Network/virtualNetworks"),
        _change("azapi_resource.law", ["delete"], "Microsoft.OperationalInsights/workspaces"),
        _change("azapi_resource.mg", ["update"], "Microsoft.Management/managementGroups"),
        _change("azapi_resource.new_vnet", ["create"], "Microsoft.Network/virtualNetworks"),
        _change(
            "azapi_resource.rule",
            ["delete"],
            "Microsoft.Network/firewallPolicies/ruleCollectionGroups",
        ),
        _change("terraform_data.x", ["delete"], None, "terraform_data"),
    ]
}


def _addresses(changes: list[plan.Change]) -> list[str]:
    return [change.address for change in changes]


def test_arm_type_is_read_without_api_version() -> None:
    changes = {change.address: change for change in plan.read_changes(PLAN)}

    assert changes["azapi_resource.vnet"].arm_type == "Microsoft.Network/virtualNetworks"
    assert changes["azapi_resource.new_vnet"].arm_type == "Microsoft.Network/virtualNetworks"
    assert changes["terraform_data.x"].arm_type is None


def test_only_protected_deletes_and_replacements_are_reported() -> None:
    found = plan.unexpected_destroys(plan.read_changes(PLAN), [], TODAY)
    assert _addresses(found) == ["azapi_resource.vnet", "azapi_resource.law"]


def test_allowance_is_honoured_until_its_date() -> None:
    changes = plan.read_changes(PLAN)
    valid = plan.Allowance("azapi_resource.vnet", TODAY, "作り直す")
    expired = plan.Allowance("azapi_resource.law", TODAY - datetime.timedelta(days=1), "期限切れ")

    found = plan.unexpected_destroys(changes, [valid, expired], TODAY)

    assert _addresses(found) == ["azapi_resource.law"]


def test_allowlist_file(tmp_path: Path) -> None:
    assert plan.load_allowlist(tmp_path / "missing.yaml") == []

    empty = tmp_path / "empty.yaml"
    empty.write_text("allow: []\n", encoding="utf-8")
    assert plan.load_allowlist(empty) == []

    path = tmp_path / "allow.yaml"
    path.write_text(
        "allow:\n  - address: azapi_resource.vnet\n    until: 2027-01-31\n    reason: 作り直す\n",
        encoding="utf-8",
    )
    assert plan.load_allowlist(path) == [
        plan.Allowance("azapi_resource.vnet", datetime.date(2027, 1, 31), "作り直す")
    ]


def test_repository_allowlist_is_readable(repo) -> None:
    assert isinstance(plan.load_allowlist(repo.config / "destroy-allowlist.yaml"), list)


def test_load_changes_reads_terraform_show_json(tmp_path: Path) -> None:
    path = tmp_path / "tfplan.json"
    path.write_text(json.dumps(PLAN), encoding="utf-8")
    assert len(plan.load_changes(path)) == 6
    assert plan.read_changes({}) == []
