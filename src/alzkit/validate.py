"""基盤設定の検証。

スキーマで形を検証し、そのあとスキーマでは表せない規則を検証する。
`strict` のときは、仮の値（00000000-... の ID、example ドメインのメール）も誤りにする。
"""

from __future__ import annotations

import ipaddress
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from alzkit import config, library, schema
from alzkit.paths import RepoPaths
from alzkit.problems import Problem, has_errors

PLACEHOLDER_GUID = "00000000-0000-0000-0000-000000000000"
PLACEHOLDER_EMAIL_SUFFIXES = (".invalid", ".example", ".test", ".localhost")
PLACEHOLDER_EMAIL_DOMAINS = ("example.com", "example.net", "example.org")


def is_placeholder_email(email: str) -> bool:
    domain = email.rsplit("@", 1)[-1].lower()
    return (
        domain.endswith(PLACEHOLDER_EMAIL_SUFFIXES)
        or domain in PLACEHOLDER_EMAIL_DOMAINS
        or domain.endswith(tuple(f".{d}" for d in PLACEHOLDER_EMAIL_DOMAINS))
    )


def validate_config(paths: RepoPaths, *, strict: bool = False) -> list[Problem]:
    platform_path = paths.config / "platform.yaml"
    platform_source = paths.relative(platform_path)
    if not platform_path.is_file():
        return [Problem(platform_source, "", "ファイルがありません")]

    platform = config.read_yaml(platform_path)
    problems = schema.validate(platform, "platform.schema.json", paths.schemas, platform_source)

    toggle_keys = list(config.read_toggle_definitions(paths.schemas))
    profiles: dict[str, Any] = {}
    for profile_path in sorted((paths.config / "profiles").glob("*.yaml")):
        profile = config.read_yaml(profile_path)
        profiles[profile_path.stem] = profile
        source = paths.relative(profile_path)
        found = schema.validate(profile, "profile.schema.json", paths.schemas, source)
        problems += found or _check_profile(profile["toggles"], toggle_keys, source)

    problems += _check_optional_files(paths)

    # 形が正しくないと以降の規則を評価できない。
    if has_errors(problems):
        return problems

    if platform["profile"] not in profiles:
        problems.append(
            Problem(
                platform_source,
                "/profile",
                f"config/profiles/{platform['profile']}.yaml がありません",
            )
        )
        return problems

    problems += _check_regions(platform, platform_source)
    problems += _check_subscriptions(platform, platform_source)
    problems += _check_placeholders(platform, platform_source, strict=strict)
    problems += _check_hierarchy(paths, platform)
    return problems


def _check_optional_files(paths: RepoPaths) -> list[Problem]:
    """platform.yaml 以外の設定ファイル。あれば検証する。"""
    problems: list[Problem] = []

    roles_path = paths.config / "policy-roles.yaml"
    if roles_path.is_file():
        source = paths.relative(roles_path)
        data = config.read_yaml(roles_path)
        found = schema.validate(data, "policy-roles.schema.json", paths.schemas, source)
        if not found:
            ids = Counter(role["id"] for role in data["roles"])
            found = [
                Problem(source, "/roles", f"ロール {role_id} が重複しています")
                for role_id, count in ids.items()
                if count > 1
            ]
        problems += found

    stacks_path = paths.config / "stacks.yaml"
    if stacks_path.is_file():
        source = paths.relative(stacks_path)
        data = config.read_yaml(stacks_path)
        found = schema.validate(data, "stacks.schema.json", paths.schemas, source)
        if not found:
            names = Counter(stack["name"] for stack in data["stacks"])
            found = [
                Problem(source, "/stacks", f"スタック {name} が重複しています")
                for name, count in names.items()
                if count > 1
            ]
            # plan は読み取り専用の ID。apply には使わない。
            found += [
                Problem(source, f"/stacks/{index}/identity", "plan は apply 用の ID に使えません")
                for index, stack in enumerate(data["stacks"])
                if stack["identity"] == "plan"
            ]
        problems += found

    policy_path = paths.config / "policy.yaml"
    if policy_path.is_file():
        source = paths.relative(policy_path)
        data = config.read_yaml(policy_path)
        found = schema.validate(data, "policy.schema.json", paths.schemas, source)
        if not found:
            keys = config.read_toggle_definitions(paths.schemas)
            found += [
                Problem(
                    source,
                    f"/gated_assignments/{index}/toggle",
                    f"切り替え項目 '{gate['toggle']}' はありません",
                )
                for index, gate in enumerate(data["gated_assignments"])
                if gate["toggle"] not in keys
            ]
            names = Counter(
                name for gate in data["gated_assignments"] for name in gate["assignments"]
            )
            found += [
                Problem(source, "/gated_assignments", f"割り当て {name} が重複しています")
                for name, count in names.items()
                if count > 1
            ]
        problems += found

    logging_path = paths.config / "logging.yaml"
    if logging_path.is_file():
        problems += schema.validate(
            config.read_yaml(logging_path),
            "logging.schema.json",
            paths.schemas,
            paths.relative(logging_path),
        )

    seed_path = paths.config / "seed.yaml"
    if seed_path.is_file():
        problems += schema.validate(
            config.read_yaml(seed_path),
            "seed.schema.json",
            paths.schemas,
            paths.relative(seed_path),
        )
    return problems


def _check_hierarchy(paths: RepoPaths, platform: Mapping[str, Any]) -> list[Problem]:
    """管理グループの階層（config/management-groups.yaml）と、そこから生成した lib/ の定義。"""
    path = paths.config / "management-groups.yaml"
    if not path.is_file():
        return []
    source = paths.relative(path)
    data = config.read_yaml(path)
    problems = schema.validate(data, "management-groups.schema.json", paths.schemas, source)
    if problems:
        return problems

    hierarchy = config.resolve_hierarchy(data)
    names = Counter(group.name for group in hierarchy.groups)
    for name, count in names.items():
        if count > 1:
            problems.append(
                Problem(source, "/management_groups", f"名前 '{name}' が重複しています")
            )
    for index, group in enumerate(hierarchy.groups):
        pointer = f"/management_groups/{index}"
        if group.level == 0:
            problems.append(
                Problem(
                    source,
                    f"{pointer}/parent",
                    f"親 '{group.parent}' が、これより前にありません。親を先に書いてください",
                )
            )
        elif group.level > config.MAX_MANAGEMENT_GROUP_DEPTH:
            problems.append(
                Problem(
                    source,
                    pointer,
                    f"階層が深すぎます（最上位から {group.level} 段。"
                    f"{config.MAX_MANAGEMENT_GROUP_DEPTH} 段まで）",
                )
            )

    # 基盤用サブスクリプションは、どれも 1 か所に置く。
    # 置き忘れると、ポリシーが意図どおりに掛からない。
    placed = Counter(key for group in hierarchy.groups for key in group.subscriptions)
    for key in platform["subscriptions"]:
        if placed[key] != 1:
            problems.append(
                Problem(
                    source,
                    "/management_groups",
                    f"基盤用サブスクリプション '{key}' を置く管理グループは、"
                    f"ちょうど 1 つにしてください（現在 {placed[key]} 個）",
                )
            )
    for key in sorted(set(placed) - set(platform["subscriptions"])):
        problems.append(
            Problem(
                source,
                "/management_groups",
                f"基盤用サブスクリプション '{key}' が config/platform.yaml にありません",
            )
        )

    if not has_errors(problems):
        problems += library.check(paths)
    return problems


def _check_regions(platform: Mapping[str, Any], source: str) -> list[Problem]:
    problems: list[Problem] = []
    regions: Mapping[str, Any] = platform["regions"]

    primaries = [name for name, region in regions.items() if region["role"] == "primary"]
    if len(primaries) != 1:
        problems.append(
            Problem(
                source,
                "/regions",
                f"role: primary のリージョンはちょうど 1 つにしてください（現在 {len(primaries)} 個）",  # noqa: E501
            )
        )

    short_names = Counter(region["short_name"] for region in regions.values())
    for short_name, count in short_names.items():
        if count > 1:
            problems.append(
                Problem(source, "/regions", f"short_name '{short_name}' が重複しています")
            )

    spaces: dict[str, ipaddress.IPv4Network] = {}
    for name, region in regions.items():
        pointer = f"/regions/{name}/address_space"
        try:
            space = ipaddress.IPv4Network(region["address_space"])
        except ValueError as error:
            problems.append(Problem(source, pointer, f"CIDR として読めません: {error}"))
            continue
        if not space.is_private or not 8 <= space.prefixlen <= 20:
            problems.append(
                Problem(source, pointer, "プライベートアドレスの /8〜/20 にしてください")
            )
        for other, taken in spaces.items():
            if space.overlaps(taken):
                problems.append(Problem(source, pointer, f"{other} の範囲と重なっています"))
        spaces[name] = space
    return problems


def _check_subscriptions(platform: Mapping[str, Any], source: str) -> list[Problem]:
    values = [*platform["subscriptions"].values(), platform["control_plane"]["subscription_id"]]
    real_ids = Counter(value for value in values if value != PLACEHOLDER_GUID)
    problems = [
        Problem(
            source,
            "/subscriptions",
            f"サブスクリプション ID {value} が複数の用途に指定されています",
        )
        for value, count in real_ids.items()
        if count > 1
    ]
    # 予算は、基盤用サブスクリプションのすべてに、過不足なく書く。
    for key in sorted(set(platform["subscriptions"]) ^ set(platform["budgets"])):
        problems.append(
            Problem(source, f"/budgets/{key}", "subscriptions と budgets のキーをそろえてください")
        )
    return problems


def _check_profile(toggles: Mapping[str, Any], keys: Iterable[str], source: str) -> list[Problem]:
    """プロファイルは、すべての切り替え項目に値を書く。"""
    problems = [
        Problem(source, "/toggles", f"切り替え項目 '{key}' の値がありません")
        for key in keys
        if key not in toggles
    ]
    if toggles.get("log_replication") and toggles.get("vm_insights"):
        problems.append(
            Problem(
                source,
                "/toggles",
                "log_replication と vm_insights は併用できません"
                "（複製先のワークスペースが VM Insights に対応していない）",
            )
        )
    return problems


def _check_placeholders(platform: Mapping[str, Any], source: str, *, strict: bool) -> list[Problem]:
    level = "error" if strict else "warning"
    problems: list[Problem] = []

    if platform["tenant_id"] == PLACEHOLDER_GUID:
        problems.append(Problem(source, "/tenant_id", "仮の値のままです", level))
    for name, value in platform["subscriptions"].items():
        if value == PLACEHOLDER_GUID:
            problems.append(Problem(source, f"/subscriptions/{name}", "仮の値のままです", level))
    if platform["control_plane"]["subscription_id"] == PLACEHOLDER_GUID:
        problems.append(
            Problem(source, "/control_plane/subscription_id", "仮の値のままです", level)
        )
    for name, emails in platform["contacts"].items():
        for index, email in enumerate(emails):
            if is_placeholder_email(email):
                problems.append(
                    Problem(
                        source,
                        f"/contacts/{name}/{index}",
                        f"仮のメールアドレスです: {email}",
                        level,
                    )
                )
    return problems
