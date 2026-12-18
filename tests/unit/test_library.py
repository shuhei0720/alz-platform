from __future__ import annotations

import json
import re

import pytest
import yaml

from alzkit import config, library
from alzkit.paths import RepoPaths

ARCHITECTURES = "lib/architecture_definitions"


def _architecture(repo: RepoPaths, key: str) -> dict:
    platform = config.load(repo.config, repo.schemas)
    return library.architecture(platform, config.load_hierarchy(repo.config), key)


@pytest.mark.req("FR-GOV-01")
def test_architecture_lists_every_group_under_the_existing_top_group(repo: RepoPaths) -> None:
    definition = _architecture(repo, "root")
    groups = {group["id"]: group for group in definition["management_groups"]}

    assert definition["name"] == "alz-hierarchy"
    # 最上位は種まきが作るので、プロバイダーには「既にある」と伝える。
    assert groups["alz"]["exists"] is True and groups["alz"]["parent_id"] is None
    assert groups["alz"]["archetypes"] == ["root", "root_custom"]
    assert all(not group["exists"] for key, group in groups.items() if key != "alz")
    assert groups["alz-corp"]["parent_id"] == "alz-landingzones"
    assert groups["alz-corp"]["archetypes"] == ["corp"]
    assert len(groups) == 11


@pytest.mark.req("FR-GOV-03")
def test_both_hierarchies_apply_the_same_archetypes(repo: RepoPaths) -> None:
    """検証用の階層に、本番と同じポリシーのまとまりを適用すること。"""

    def archetypes(key: str, top_id: str) -> dict[str, list[str]]:
        return {
            group["id"].removeprefix(top_id): group["archetypes"]
            for group in _architecture(repo, key)["management_groups"]
        }

    assert archetypes("root", "alz") == archetypes("canary", "alz-canary")


def test_generate_writes_what_check_expects(scratch_repo: RepoPaths) -> None:
    directory = scratch_repo.root / ARCHITECTURES
    for path in directory.iterdir():
        path.unlink()
    (directory / "old.alz_architecture_definition.json").write_text("{}", encoding="utf-8")

    problems = library.check(scratch_repo)
    assert [problem.message[:10] for problem in problems] == [
        "ファイルがありません",
        "ファイルがありません",
        "設定にない階層の定義",
    ]

    changed = library.generate(scratch_repo)

    assert sorted(path.name for path in changed) == [
        "alz-canary-hierarchy.alz_architecture_definition.json",
        "alz-hierarchy.alz_architecture_definition.json",
        "old.alz_architecture_definition.json",
    ]
    assert library.check(scratch_repo) == []
    assert library.generate(scratch_repo) == []


def test_check_reports_definitions_that_no_longer_match_the_config(
    scratch_repo: RepoPaths,
) -> None:
    path = scratch_repo.config / "management-groups.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["management_groups"].append(
        {"name": "extra", "display_name": "Extra", "archetypes": ["sandbox"]}
    )
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    problems = library.check(scratch_repo)

    assert len(problems) == 2
    assert all("合っていません" in problem.message for problem in problems)


@pytest.mark.req("FR-GOV-02")
def test_alz_library_version_is_pinned(repo: RepoPaths) -> None:
    """ALZ ライブラリを、版を固定して参照していること。"""
    metadata = json.loads((repo.lib / "alz_library_metadata.json").read_text(encoding="utf-8"))

    assert metadata["dependencies"], "ALZ ライブラリへの参照がありません"
    for dependency in metadata["dependencies"]:
        assert re.fullmatch(r"\d{4}\.\d{2}\.\d+", dependency["ref"]), dependency


@pytest.mark.req("FR-GOV-06")
def test_platform_resources_without_the_common_tag_are_audited(repo: RepoPaths) -> None:
    """基盤のサブスクリプションで、deployed_by タグのないリソースを検出すること。"""
    archetype = json.loads(
        (
            repo.lib / "archetype_definitions" / "platform_custom.alz_archetype_definition.json"
        ).read_text(encoding="utf-8")
    )
    assert "platform_custom" in config.load_hierarchy(repo.config).group("platform").archetypes

    for name in archetype["policy_assignments"]:
        path = repo.lib / "policy_assignments" / f"{name}.alz_policy_assignment.json"
        assignment = json.loads(path.read_text(encoding="utf-8"))
        assert assignment["name"] == name and len(name) <= 24
        properties = assignment["properties"]
        assert properties["parameters"]["mandatoryTags"]["value"] == ["deployed_by"]
        assert properties["parameters"]["effect"]["value"] == "Audit"
    assert len(archetype["policy_assignments"]) == 2


def test_local_archetypes_and_assignments_are_consistent(repo: RepoPaths) -> None:
    """lib/ のアーキタイプと lib/ の割り当てに、過不足がないこと。"""
    listed: set[str] = set()
    for path in (repo.lib / "archetype_definitions").glob("*.alz_archetype_definition.json"):
        archetype = json.loads(path.read_text(encoding="utf-8"))
        assert path.name == f"{archetype['name']}.alz_archetype_definition.json"
        listed |= set(archetype["policy_assignments"])
    present = {
        path.name.removesuffix(".alz_policy_assignment.json")
        for path in (repo.lib / "policy_assignments").glob("*.alz_policy_assignment.json")
    }

    assert listed == present
