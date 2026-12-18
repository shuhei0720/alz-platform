"""Terraform（modules/config）と Python（alzkit.config）が同じ値を出すことの確認。

切り替え項目の解決は両方に実装がある。片方だけ変えるとデプロイ内容と
テストの期待がずれるので、同じ入力から同じ結果になることを確認する。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path

import pytest
import yaml

from alzkit import config, naming
from alzkit.paths import RepoPaths

TERRAFORM = shutil.which("terraform")

CASES = {
    "free": {},
    "production": {"profile": "production"},
    "overrides": {
        "profile": "production",
        "toggle_overrides": {"ddos_protection": "ip", "bastion_sku": "Basic"},
        "regions": {
            "japaneast": {
                "role": "primary",
                "short_name": "jpe",
                "toggle_overrides": {"firewall": False},
            },
            "japanwest": {"role": "secondary", "short_name": "jpw"},
        },
    },
}


def _run(arguments: list[str], work_dir: Path) -> str:
    env = {**os.environ, "TF_IN_AUTOMATION": "1", "CHECKPOINT_DISABLE": "1"}
    result = subprocess.run(
        [TERRAFORM, *arguments], cwd=work_dir, env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, (
        f"terraform {arguments[0]} が失敗:\n{result.stdout}\n{result.stderr}"
    )
    return result.stdout


def _terraform_outputs(module_dir: Path, config_dir: Path, work_dir: Path) -> dict:
    # 各スタックと同じく相対パスで参照する。絶対パスだと Terraform がモジュールを
    # .terraform/ に写すため、モジュールから見た schemas/ の位置が変わる。
    source = Path(os.path.relpath(module_dir, work_dir)).as_posix()
    (work_dir / "main.tf").write_text(
        f'module "config" {{\n  source     = "{source}"\n'
        f'  config_dir = "{config_dir.as_posix()}"\n}}\n\n'
        'output "config" {\n  value = module.config\n}\n',
        encoding="utf-8",
    )
    _run(["init", "-backend=false", "-input=false"], work_dir)
    _run(["apply", "-auto-approve", "-input=false"], work_dir)
    return json.loads(_run(["output", "-json", "config"], work_dir))


@pytest.mark.req("NFR-TST-04")
@pytest.mark.parametrize("case", sorted(CASES))
def test_terraform_and_python_resolve_the_same_values(
    case: str, repo: RepoPaths, scratch_repo: RepoPaths, tmp_path: Path
) -> None:
    if TERRAFORM is None:
        if os.environ.get("CI"):
            pytest.fail("CI では terraform が必要です")
        pytest.skip("terraform が見つかりません")

    platform_path = scratch_repo.config / "platform.yaml"
    platform = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
    platform.update(CASES[case])
    platform_path.write_text(yaml.safe_dump(platform, allow_unicode=True), encoding="utf-8")

    work_dir = tmp_path / "terraform"
    work_dir.mkdir()
    from_terraform = _terraform_outputs(
        repo.root / "modules" / "config", scratch_repo.config, work_dir
    )
    from_python = config.load(scratch_repo.config, scratch_repo.schemas)

    assert from_terraform["toggles"] == dict(from_python.toggles)
    assert from_terraform["primary_region"] == from_python.primary_region.name
    assert from_terraform["regions"] == {
        name: {key: value for key, value in asdict(region).items() if key != "name"}
        for name, region in from_python.regions.items()
    }
    for key in (
        "root_id",
        "root_display_name",
        "tenant_id",
        "profile",
        "subscriptions",
        "budgets",
        "contacts",
        "tags",
    ):
        assert from_terraform[key] == getattr(from_python, key), key

    # 命名規則も両方に実装がある。
    assert from_terraform["control_plane"] == asdict(naming.control_plane(from_python))
    assert from_terraform["github"] == asdict(from_python.github)
    assert from_terraform["oidc_subject_prefix"] == naming.oidc_subject_prefix(from_python)
    assert from_terraform["management_group_ids"] == naming.management_group_ids(from_python)
    assert from_terraform["state_container_prefix"] + "x" == naming.state_container("x")
    assert from_terraform["stacks"] == [
        {
            **asdict(stack),
            "resource_types": list(stack.resource_types),
            "resource_providers": list(stack.resource_providers),
        }
        for stack in config.load_stacks(scratch_repo.config)
    ]
    logging = config.load_logging(scratch_repo.config)
    assert from_terraform["logging"] == {
        **asdict(logging),
        "daily_cap_alert_gb": logging.daily_cap_alert_gb,
    }
    hierarchy = config.load_hierarchy(scratch_repo.config)
    assert from_terraform["hierarchies"] == naming.hierarchies(from_python, hierarchy)
    assert from_terraform["platform_resources"] == naming.platform_resources(from_python)
    assert from_terraform["excluded_policy_assignments"] == config.excluded_policy_assignments(
        from_python, config.load_policy_gates(scratch_repo.config)
    )
    assert from_terraform["policy_role_ids"] == list(config.load_policy_roles(scratch_repo.config))
