"""単体テストの共通部品。Azure には接続しない。"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from alzkit.arm import ArmWriter
from alzkit.paths import RepoPaths

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def repo() -> RepoPaths:
    """このリポジトリそのもの。読むだけのテストに使う。"""
    return RepoPaths(REPO_ROOT)


@pytest.fixture
def scratch_repo(tmp_path: Path) -> RepoPaths:
    """config/、schemas/、lib/ を写した作業用のリポジトリ。書き換えるテストに使う。"""
    for name in ("config", "schemas", "lib"):
        shutil.copytree(REPO_ROOT / name, tmp_path / name)
    (tmp_path / "docs").mkdir()
    return RepoPaths(tmp_path)


@pytest.fixture
def edit_platform(scratch_repo: RepoPaths) -> Callable[[Callable[[dict[str, Any]], None]], None]:
    """作業用リポジトリの platform.yaml を書き換える。"""

    def edit(change: Callable[[dict[str, Any]], None]) -> None:
        path = scratch_repo.config / "platform.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    return edit


class FakeToken:
    token = "token"
    expires_on = 2**62


class FakeCredential:
    def get_token(self, *scopes: str) -> FakeToken:
        return FakeToken()


class FakeArm:
    """メモリ上の Azure Resource Manager。PUT したものを GET で返す。"""

    _PROVIDER = re.compile(r"^/subscriptions/[^/]+/providers/[^/]+(/register)?$")

    def __init__(self) -> None:
        self.resources: dict[str, dict[str, Any]] = {}
        self.registered: set[str] = set()
        self.requests: list[httpx.Request] = []

    @property
    def writes(self) -> list[httpx.Request]:
        return [request for request in self.requests if request.method != "GET"]

    def find(self, suffix: str) -> dict[str, Any]:
        """ID の末尾が `suffix` のリソース。ちょうど 1 つあること。"""
        found = [value for key, value in self.resources.items() if key.endswith(suffix.lower())]
        assert len(found) == 1, f"{suffix}: {len(found)} 件"
        return found[0]

    def descendants(self, group: str) -> list[dict[str, Any]]:
        """管理グループの下にあるサブスクリプション（PUT で関連付けたもの）。"""
        prefix = f"{group.lower()}/subscriptions/"
        return [
            {
                "name": key.removeprefix(prefix),
                "type": "Microsoft.Management/managementGroups/subscriptions",
                "properties": {"parent": {"id": group}},
            }
            for key in self.resources
            if key.startswith(prefix)
        ]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        key = path.lower()

        if self._PROVIDER.match(path):
            if request.method == "POST":
                self.registered.add(key.removesuffix("/register"))
                return httpx.Response(200, json={})
            state = "Registered" if key in self.registered else "NotRegistered"
            return httpx.Response(200, json={"registrationState": state})

        if request.method == "GET" and key.endswith("/descendants"):
            group = key.removesuffix("/descendants")
            if group not in self.resources:
                return httpx.Response(404, json={"error": {"code": "NotFound"}})
            return httpx.Response(200, json={"value": self.descendants(group)})

        if request.method == "GET":
            if key not in self.resources:
                return httpx.Response(404, json={"error": {"code": "ResourceNotFound"}})
            return httpx.Response(200, json=self.resources[key])

        if request.method == "PUT":
            created = key not in self.resources
            resource = {"id": path, "name": path.rsplit("/", 1)[-1], **json.loads(request.content)}
            if "/userassignedidentities/" in key and "/federatedidentitycredentials/" not in key:
                resource["properties"] = {
                    "principalId": str(uuid.uuid5(uuid.NAMESPACE_URL, f"principal:{key}")),
                    "clientId": str(uuid.uuid5(uuid.NAMESPACE_URL, f"client:{key}")),
                }
            self.resources[key] = resource
            return httpx.Response(201 if created else 200, json=resource)

        if request.method == "DELETE":
            if self.resources.pop(key, None) is None:
                return httpx.Response(404, json={"error": {"code": "ResourceNotFound"}})
            return httpx.Response(200)

        return httpx.Response(405)


@pytest.fixture
def fake_arm() -> FakeArm:
    return FakeArm()


@pytest.fixture
def arm_writer(fake_arm: FakeArm) -> Iterator[ArmWriter]:
    sleeps: list[float] = []
    with ArmWriter(
        FakeCredential(), transport=httpx.MockTransport(fake_arm.handler), sleep=sleeps.append
    ) as writer:
        yield writer
