from __future__ import annotations

import pytest

from alzkit import config, schema
from alzkit.paths import RepoPaths


def test_all_schemas_load(repo: RepoPaths) -> None:
    schemas = schema.load_schemas(repo.schemas)
    assert {"platform.schema.json", "profile.schema.json", "toggles.schema.json"} <= set(schemas)


def test_every_toggle_has_a_label_for_forms(repo: RepoPaths) -> None:
    """ポータルのフォームと文書に使うため、全項目に題名と説明があること。"""
    for key, item in config.read_toggle_definitions(repo.schemas).items():
        assert item.get("title"), key
        assert item.get("description"), key


def test_repository_config_matches_schema(repo: RepoPaths) -> None:
    platform = config.read_yaml(repo.config / "platform.yaml")
    assert schema.validate(platform, "platform.schema.json", repo.schemas, "platform.yaml") == []
    settings = config.read_yaml(repo.config / "settings.yaml")
    assert schema.validate(settings, "settings.schema.json", repo.schemas, "settings.yaml") == []

    profiles = sorted((repo.config / "profiles").glob("*.yaml"))
    assert {path.stem for path in profiles} == {"free", "production"}
    for path in profiles:
        profile = config.read_yaml(path)
        assert schema.validate(profile, "profile.schema.json", repo.schemas, path.name) == []


@pytest.mark.parametrize(
    ("change", "location"),
    [
        ({"root_id": "Has-Upper"}, "/root_id"),
        ({"tenant_id": "not-a-guid"}, "/tenant_id"),
        ({"unknown_key": 1}, "/"),
        # 運用で変える設定は、別のファイル（settings.yaml）に書く。プロファイルも。
        ({"tags": {"deployed_by": "terraform"}}, "/"),
        ({"profile": "free"}, "/"),
    ],
)
def test_invalid_platform_is_rejected(repo: RepoPaths, change: dict, location: str) -> None:
    platform = {**config.read_yaml(repo.config / "platform.yaml"), **change}
    problems = schema.validate(platform, "platform.schema.json", repo.schemas, "platform.yaml")
    assert location in [problem.location for problem in problems]


@pytest.mark.parametrize(
    ("change", "location"),
    [
        ({"unknown_key": 1}, "/"),
        ({"tags": {"deployed_by": "manual"}}, "/tags/deployed_by"),
        ({"contacts": {"security": [], "platform_alerts": ["a@b.jp"]}}, "/contacts/security"),
        ({"reservations": [{"name": "Lab", "prefix": "10.9.0.0/24"}]}, "/reservations/0/name"),
        ({"profile": "cheap"}, "/profile"),
        ({"toggles": {"firewall_sku": "Huge"}}, "/toggles/firewall_sku"),
        ({"toggles": {"no_such_toggle": True}}, "/toggles"),
        # 種まきで決める設定（信頼するリポジトリなど）は、ここには書けない。
        ({"github": {"owner": "someone"}}, "/"),
    ],
)
def test_invalid_settings_are_rejected(repo: RepoPaths, change: dict, location: str) -> None:
    settings = {**config.read_yaml(repo.config / "settings.yaml"), **change}
    problems = schema.validate(settings, "settings.schema.json", repo.schemas, "settings.yaml")
    assert location in [problem.location for problem in problems]


@pytest.mark.parametrize(
    ("change", "location"),
    [({"firewall": "yes"}, "/toggles/firewall"), ({"no_such_toggle": True}, "/toggles")],
)
def test_invalid_profile_is_rejected(repo: RepoPaths, change: dict, location: str) -> None:
    profile = config.read_yaml(repo.config / "profiles" / "free.yaml")
    profile["toggles"].update(change)
    problems = schema.validate(profile, "profile.schema.json", repo.schemas, "free.yaml")
    assert [problem.location for problem in problems] == [location]
