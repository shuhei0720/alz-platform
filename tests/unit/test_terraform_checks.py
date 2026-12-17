from __future__ import annotations

from pathlib import Path

import pytest

from alzkit import terraform
from alzkit.paths import RepoPaths


def _module(root: Path, relative: str, *, with_test: bool = False) -> Path:
    directory = root / relative
    directory.mkdir(parents=True)
    (directory / "terraform.tf").write_text("terraform {}\n", encoding="utf-8")
    if with_test:
        (directory / "tests").mkdir()
        (directory / "tests" / "main.tftest.hcl").write_text("", encoding="utf-8")
    return directory


def _commands(steps: list[terraform.Step], root: Path) -> list[tuple[str, str]]:
    return [(step.directory.relative_to(root).as_posix(), " ".join(step.command)) for step in steps]


def test_discover_finds_modules_and_stacks_but_not_caches_or_fixtures(tmp_path: Path) -> None:
    module = _module(tmp_path, "modules/config")
    stack = _module(tmp_path, "stacks/bootstrap")
    _module(tmp_path, "stacks/bootstrap/.terraform/modules/config")
    _module(tmp_path, "modules/config/tests/fixtures/sample")
    _module(tmp_path, "elsewhere/ignored")

    assert terraform.discover(RepoPaths(tmp_path)) == [module, stack]


def test_discover_without_stacks_directory(tmp_path: Path) -> None:
    module = _module(tmp_path, "modules/config")

    assert terraform.discover(RepoPaths(tmp_path)) == [module]


def test_repository_module_is_discovered(repo: RepoPaths) -> None:
    assert repo.root / "modules" / "config" in terraform.discover(repo)


def test_steps_run_terraform_test_only_where_tests_exist(tmp_path: Path) -> None:
    _module(tmp_path, "modules/a", with_test=True)
    _module(tmp_path, "modules/b")
    paths = RepoPaths(tmp_path)

    assert _commands(terraform.plan_steps(paths, tflint=False), tmp_path) == [
        (".", "terraform fmt -check -recursive -diff"),
        ("modules/a", "terraform init -backend=false -input=false"),
        ("modules/a", "terraform validate"),
        ("modules/a", "terraform test"),
        ("modules/b", "terraform init -backend=false -input=false"),
        ("modules/b", "terraform validate"),
    ]

    with_tflint = terraform.plan_steps(paths, tflint=True)
    assert with_tflint[-1].command[:2] == ["tflint", "--recursive"]
    assert with_tflint[-1].directory == tmp_path


def test_check_runs_every_step_and_fails_when_any_step_fails(tmp_path: Path) -> None:
    _module(tmp_path, "modules/a")
    _module(tmp_path, "modules/b")
    seen: list[list[str]] = []

    def runner(command: list[str], directory: Path) -> int:
        seen.append(command)
        return 1 if directory.name == "a" and command[1] == "validate" else 0

    result = terraform.check(RepoPaths(tmp_path), runner, which=lambda name: f"/bin/{name}")

    assert result == 1
    # 失敗した後の手順も実行している。
    assert len(seen) == len(terraform.plan_steps(RepoPaths(tmp_path), tflint=True))


def test_check_passes_when_every_step_passes(tmp_path: Path) -> None:
    _module(tmp_path, "modules/a")

    assert (
        terraform.check(RepoPaths(tmp_path), lambda *_: 0, which=lambda name: f"/bin/{name}") == 0
    )


def test_check_needs_terraform(tmp_path: Path) -> None:
    assert terraform.check(RepoPaths(tmp_path), lambda *_: 0, which=lambda _: None) == 1


def test_missing_tflint_is_an_error_only_in_ci(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _module(tmp_path, "modules/a")
    commands: list[str] = []

    def runner(command: list[str], directory: Path) -> int:
        commands.append(command[0])
        return 0

    def only_terraform(name: str) -> str | None:
        return "/bin/terraform" if name == "terraform" else None

    monkeypatch.delenv("CI", raising=False)
    assert terraform.check(RepoPaths(tmp_path), runner, which=only_terraform) == 0
    assert "tflint" not in commands

    monkeypatch.setenv("CI", "true")
    assert terraform.check(RepoPaths(tmp_path), runner, which=only_terraform) == 1
