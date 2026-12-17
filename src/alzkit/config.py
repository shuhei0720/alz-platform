"""基盤設定の読み込みと、切り替え項目の解決。

解決の規則（Terraform の modules/config と同じ）:

1. 全体の値 = プロファイルの既定値 に `toggle_overrides` を上書きしたもの
2. リージョンの値 = 全体の値のうちリージョン単位の項目 に、
   そのリージョンの `toggle_overrides` を上書きしたもの
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

TOGGLES_SCHEMA = "toggles.schema.json"


def read_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class ToggleKeys:
    """切り替え項目のキー。スキーマから読む。"""

    all: tuple[str, ...]
    regional: tuple[str, ...]


def read_toggle_keys(schemas_dir: Path) -> ToggleKeys:
    schema = json.loads((schemas_dir / TOGGLES_SCHEMA).read_text(encoding="utf-8"))
    defs = schema["$defs"]
    return ToggleKeys(
        all=tuple(defs["all_partial"]["properties"]),
        regional=tuple(defs["regional_partial"]["properties"]),
    )


@dataclass(frozen=True)
class Region:
    name: str
    role: str
    short_name: str
    toggles: Mapping[str, Any]


@dataclass(frozen=True)
class GitHubRepository:
    owner: str
    owner_id: int
    repository: str
    repository_id: int


@dataclass(frozen=True)
class Platform:
    root_id: str
    root_display_name: str
    tenant_id: str
    profile: str
    subscriptions: Mapping[str, str]
    control_plane_subscription_id: str
    github: GitHubRepository
    regions: Mapping[str, Region]
    toggles: Mapping[str, Any]
    contacts: Mapping[str, list[str]]
    tags: Mapping[str, str]

    @property
    def primary_region(self) -> Region:
        primaries = [region for region in self.regions.values() if region.role == "primary"]
        if len(primaries) != 1:
            raise ValueError(f"primary のリージョンが {len(primaries)} 個あります")
        return primaries[0]

    def is_enabled(self, toggle: str, region: Region | None = None) -> bool:
        """切り替え項目が有効か。`region` を渡すと、そのリージョンでの値を見る。

        真偽値の項目は true、選択式の項目は "none" 以外を有効とみなす。
        """
        if region is not None and toggle in region.toggles:
            value = region.toggles[toggle]
        else:
            value = self.toggles[toggle]
        return value not in (False, "none")

    def enabled_regions(self, toggle: str) -> list[Region]:
        """リージョン単位の切り替え項目 `toggle` が有効なリージョン。"""
        return [region for region in self.regions.values() if self.is_enabled(toggle, region)]


def resolve(platform: Mapping[str, Any], profile: Mapping[str, Any], keys: ToggleKeys) -> Platform:
    """検証済みの設定から、切り替え項目を解決した `Platform` を作る。"""
    toggles = {**profile["toggles"], **platform.get("toggle_overrides", {})}
    regions = {
        name: Region(
            name=name,
            role=region["role"],
            short_name=region["short_name"],
            toggles={
                **{key: toggles[key] for key in keys.regional},
                **region.get("toggle_overrides", {}),
            },
        )
        for name, region in platform["regions"].items()
    }
    return Platform(
        root_id=platform["root_id"],
        root_display_name=platform["root_display_name"],
        tenant_id=platform["tenant_id"],
        profile=platform["profile"],
        subscriptions=dict(platform["subscriptions"]),
        control_plane_subscription_id=platform["control_plane"]["subscription_id"],
        github=GitHubRepository(**platform["github"]),
        regions=regions,
        toggles=toggles,
        contacts={name: list(emails) for name, emails in platform["contacts"].items()},
        tags=dict(platform["tags"]),
    )


def load(config_dir: Path, schemas_dir: Path) -> Platform:
    """`config_dir` の設定を読んで解決する。検証は `alzkit.validate` が行う。"""
    platform = read_yaml(config_dir / "platform.yaml")
    profile = read_yaml(config_dir / "profiles" / f"{platform['profile']}.yaml")
    return resolve(platform, profile, read_toggle_keys(schemas_dir))


def load_policy_roles(config_dir: Path) -> dict[str, str]:
    """ポリシーのマネージド ID に割り当ててよいロール。ID から名前への対応。"""
    data = read_yaml(config_dir / "policy-roles.yaml")
    return {role["id"]: role["name"] for role in data["roles"]}


def load_plan_client_id(config_dir: Path) -> str | None:
    """plan 用の ID のクライアント ID。種まきがまだなら None。"""
    path = config_dir / "seed.yaml"
    if not path.is_file():
        return None
    return read_yaml(path)["plan_client_id"]


@dataclass(frozen=True)
class Stack:
    name: str
    identity: str
    layer: str


def load_stacks(config_dir: Path) -> list[Stack]:
    """スタックの一覧。デプロイする順に並んでいる。"""
    return [Stack(**stack) for stack in read_yaml(config_dir / "stacks.yaml")["stacks"]]
