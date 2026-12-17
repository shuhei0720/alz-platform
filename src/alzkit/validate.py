"""基盤設定の検証。

スキーマで形を検証し、そのあとスキーマでは表せない規則を検証する。
`strict` のときは、仮の値（00000000-... の ID、example ドメインのメール）も誤りにする。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from alzkit import config, schema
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

    profiles: dict[str, Any] = {}
    for profile_path in sorted((paths.config / "profiles").glob("*.yaml")):
        profile = config.read_yaml(profile_path)
        profiles[profile_path.stem] = profile
        problems += schema.validate(
            profile, "profile.schema.json", paths.schemas, paths.relative(profile_path)
        )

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

    resolved = config.resolve(
        platform, profiles[platform["profile"]], config.read_toggle_keys(paths.schemas)
    )
    problems += _check_regions(platform, platform_source)
    problems += _check_subscriptions(platform, platform_source)
    problems += _check_toggles(resolved.toggles, platform_source)
    problems += _check_placeholders(platform, platform_source, strict=strict)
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
    return problems


def _check_subscriptions(platform: Mapping[str, Any], source: str) -> list[Problem]:
    values = [*platform["subscriptions"].values(), platform["control_plane"]["subscription_id"]]
    real_ids = Counter(value for value in values if value != PLACEHOLDER_GUID)
    return [
        Problem(
            source,
            "/subscriptions",
            f"サブスクリプション ID {value} が複数の用途に指定されています",
        )
        for value, count in real_ids.items()
        if count > 1
    ]


def _check_toggles(toggles: Mapping[str, Any], source: str) -> list[Problem]:
    if toggles["portal_agent"] and not toggles["portal"]:
        return [
            Problem(
                source,
                "/toggle_overrides",
                "portal_agent を有効にするには portal も有効にしてください",
            )
        ]
    return []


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
