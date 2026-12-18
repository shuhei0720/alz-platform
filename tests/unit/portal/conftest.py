"""ポータルの単体テストの共通部品。Azure の代わりに、見本のデータ（alzportal.demo）が答える。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alzkit import config
from alzkit.arm import ArmClient
from alzkit.config import Platform
from alzkit.paths import RepoPaths
from alzportal import demo
from alzportal.app import REQUEST_MARK, Services, create_app
from alzportal.directory import Directory
from alzportal.documents import Library


@pytest.fixture
def platform(repo: RepoPaths) -> Platform:
    return config.load(repo.config)


@pytest.fixture
def azure(platform: Platform) -> demo.DemoAzure:
    return demo.DemoAzure(platform)


@pytest.fixture
def directory(platform: Platform, azure: demo.DemoAzure) -> Directory:
    arm = ArmClient(demo.DemoCredential(), transport=azure.transport())
    return Directory(platform, arm, lambda: demo.LANDING_ZONES)


@pytest.fixture(scope="session")
def library() -> Library:
    return Library(RepoPaths(Path(__file__).resolve().parents[3]))


@pytest.fixture
def screens(tmp_path: Path) -> Path:
    """ビルド済みの画面の代わり。"""
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>画面</title>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log('画面')", encoding="utf-8")
    (tmp_path / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    return tmp_path


@pytest.fixture
def services(
    platform: Platform,
    azure: demo.DemoAzure,
    directory: Directory,
    library: Library,
    screens: Path,
) -> Services:
    """見本のデータでの起動と同じ組み立て。"""
    return Services(
        platform=platform,
        directory=directory,
        library=library,
        static_dir=screens,
        principal_header=demo.principal_header,
        demo=demo.Demo(azure, directory.forget),
    )


@pytest.fixture
def client(services: Services) -> TestClient:
    return TestClient(create_app(services), headers={REQUEST_MARK: "1"})


def sign_in(client: TestClient, persona: str) -> TestClient:
    """見本の人に切り替える。"""
    client.cookies.set(demo.PERSONA_COOKIE, persona)
    return client
