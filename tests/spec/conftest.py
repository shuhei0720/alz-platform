"""実環境テスト。デプロイ後の Azure が仕様を満たすかを、ARM を直接読んで確認する。

    uv run pytest tests/spec --live

- `--live` を付けないと全テストをスキップする（誤って実環境に接続しないため）。
- 認証は azure-identity の DefaultAzureCredential（CI では OIDC、手元では az login）。
- 読み取りしか行わない。
- 引数に `region` を取るテストは、設定のリージョンごとに 1 回ずつ実行する。
- `@pytest.mark.requires_toggle("firewall")` を付けたテストは、その項目が無効なら
  スキップする。`region` を取るテストでは、そのリージョンでの値を見る。
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from alzkit import config
from alzkit.arm import ArmClient
from alzkit.paths import RepoPaths
from alzkit.problems import has_errors
from alzkit.validate import validate_config

PATHS = RepoPaths(Path(__file__).resolve().parents[2])


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--live", action="store_true", help="実環境に接続してテストする")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="実環境テストは --live を付けたときだけ実行する")
    for item in items:
        item.add_marker(skip)


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "region" in metafunc.fixturenames:
        regions = config.load(PATHS.config, PATHS.schemas).regions
        metafunc.parametrize("region", list(regions.values()), ids=list(regions))


@pytest.fixture(scope="session")
def platform() -> config.Platform:
    problems = validate_config(PATHS, strict=True)
    if has_errors(problems):
        pytest.fail("設定に誤りがあります:\n" + "\n".join(str(problem) for problem in problems))
    return config.load(PATHS.config, PATHS.schemas)


@pytest.fixture(scope="session")
def arm() -> Iterator[ArmClient]:
    from azure.identity import DefaultAzureCredential

    with ArmClient(DefaultAzureCredential()) as client:
        yield client


@pytest.fixture(autouse=True)
def _skip_when_toggle_is_off(request: pytest.FixtureRequest) -> None:
    markers = list(request.node.iter_markers("requires_toggle"))
    if not markers:
        return
    platform: config.Platform = request.getfixturevalue("platform")
    region = request.getfixturevalue("region") if "region" in request.fixturenames else None
    for marker in markers:
        toggle = marker.args[0]
        if not platform.is_enabled(toggle, region):
            where = f"{region.name} で" if region else ""
            pytest.skip(f"{where}{toggle} が無効")
