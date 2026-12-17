from __future__ import annotations

import pytest

from alzkit import config, schema
from alzkit.paths import RepoPaths


def test_all_schemas_load(repo: RepoPaths) -> None:
    schemas = schema.load_schemas(repo.schemas)
    assert {"platform.schema.json", "profile.schema.json", "toggles.schema.json"} <= set(schemas)


def test_toggle_definitions_are_consistent(repo: RepoPaths) -> None:
    """項目の定義・全項目・必須項目が同じ集合で、リージョン単位の項目はその一部であること。"""
    defs = schema.load_schemas(repo.schemas)[config.TOGGLES_SCHEMA]["$defs"]
    keys = config.read_toggle_keys(repo.schemas)

    assert set(defs["items"]) == set(keys.all)
    assert set(defs["all_required"]["required"]) == set(keys.all)
    assert set(keys.regional) < set(keys.all)


def test_every_toggle_has_a_label_for_forms(repo: RepoPaths) -> None:
    """ポータルのフォームと文書に使うため、全項目に題名と説明があること。"""
    items = schema.load_schemas(repo.schemas)[config.TOGGLES_SCHEMA]["$defs"]["items"]
    for key, item in items.items():
        assert item.get("title"), key
        assert item.get("description"), key


def test_repository_config_matches_schema(repo: RepoPaths) -> None:
    platform = config.read_yaml(repo.config / "platform.yaml")
    assert schema.validate(platform, "platform.schema.json", repo.schemas, "platform.yaml") == []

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
        ({"profile": "cheap"}, "/profile"),
        ({"unknown_key": 1}, "/"),
        ({"toggle_overrides": {"firewall": "yes"}}, "/toggle_overrides/firewall"),
        ({"toggle_overrides": {"no_such_toggle": True}}, "/toggle_overrides"),
        ({"tags": {"deployed_by": "manual"}}, "/tags/deployed_by"),
        ({"contacts": {"security": [], "platform_alerts": ["a@b.jp"]}}, "/contacts/security"),
    ],
)
def test_invalid_platform_is_rejected(repo: RepoPaths, change: dict, location: str) -> None:
    platform = {**config.read_yaml(repo.config / "platform.yaml"), **change}
    problems = schema.validate(platform, "platform.schema.json", repo.schemas, "platform.yaml")
    assert location in [problem.location for problem in problems]


def test_region_override_accepts_only_regional_toggles(repo: RepoPaths) -> None:
    platform = config.read_yaml(repo.config / "platform.yaml")
    platform["regions"]["japaneast"]["toggle_overrides"] = {"sentinel": True}
    problems = schema.validate(platform, "platform.schema.json", repo.schemas, "platform.yaml")
    assert [problem.location for problem in problems] == ["/regions/japaneast/toggle_overrides"]


def test_profile_must_define_every_toggle(repo: RepoPaths) -> None:
    profile = config.read_yaml(repo.config / "profiles" / "free.yaml")
    del profile["toggles"]["firewall"]
    problems = schema.validate(profile, "profile.schema.json", repo.schemas, "free.yaml")
    assert [problem.location for problem in problems] == ["/toggles"]
