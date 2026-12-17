"""plan の検査。`terraform show -json` の出力を渡して実行する。

    terraform show -json tfplan > tfplan.json
    uv run pytest tests/plan --plan-json tfplan.json

`--plan-json` は複数回指定できる。指定がなければ全テストをスキップする。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from alzkit import plan

REPO_ROOT = Path(__file__).resolve().parents[2]


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--plan-json",
        action="append",
        default=[],
        type=Path,
        help="terraform show -json の出力ファイル（複数回指定できる）",
    )


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "changes" in metafunc.fixturenames:
        paths: list[Path] = metafunc.config.getoption("--plan-json")
        metafunc.parametrize(
            "changes", paths, indirect=True, ids=[path.as_posix() for path in paths]
        )


@pytest.fixture
def changes(request: pytest.FixtureRequest) -> list[plan.Change]:
    return plan.load_changes(request.param)


@pytest.fixture(scope="session")
def allowlist() -> list[plan.Allowance]:
    return plan.load_allowlist(REPO_ROOT / "config" / "destroy-allowlist.yaml")
