"""README のボタンが開くテンプレート（setup/azuredeploy.json）。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any

import pytest

from alzkit.paths import RepoPaths, find_repo_root
from alzsetup import signin

SETUP = find_repo_root() / "setup"


@pytest.fixture(scope="module")
def template() -> dict[str, Any]:
    return json.loads((SETUP / "azuredeploy.json").read_text(encoding="utf-8"))


def _strings(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [found for item in value.values() for found in _strings(item)]
    if isinstance(value, list):
        return [found for item in value for found in _strings(item)]
    return [value] if isinstance(value, str) else []


@pytest.mark.req("FR-SET-01")
def test_template_is_built_from_the_current_sources(template: dict[str, Any]) -> None:
    """Bicep か起動のスクリプトを直して、ビルドし忘れていないこと。"""
    strings = _strings(template)
    assert (SETUP / "start.py").read_text(encoding="utf-8") in strings

    sources = "".join(path.read_text(encoding="utf-8") for path in SETUP.glob("*.bicep"))
    for name in re.findall(r"^resource \w+ '(Microsoft\.[^']+)' = ", sources, re.MULTILINE):
        kind, version = name.split("@")
        if not kind.startswith("Microsoft.Graph/"):
            assert kind in strings, name
            assert version in strings, name
    # 環境変数の名前と、イメージ。
    for name in re.findall(r"^ +(ALZSETUP_\w+): ", sources, re.MULTILINE):
        assert name in json.dumps(template), name
    image = re.search(r"image: '([^']+)'", sources)
    assert image and image[1] in strings


@pytest.mark.skipif(not shutil.which("bicep"), reason="bicep がある所でだけ、ビルドして比べる")
def test_template_equals_a_fresh_build(template: dict[str, Any]) -> None:
    built = subprocess.run(
        ["bicep", "build", str(SETUP / "main.bicep"), "--stdout"],
        check=True,
        capture_output=True,
        text=True,
    )

    def plain(value: Any) -> Any:
        """ビルドした bicep の版と、そこから決まるハッシュを除く。"""
        if isinstance(value, dict):
            return {name: plain(item) for name, item in value.items() if name != "_generator"}
        return [plain(item) for item in value] if isinstance(value, list) else value

    assert plain(json.loads(built.stdout)) == plain(template)


@pytest.mark.req("FR-SET-02")
def test_consent_covers_exactly_the_permissions_the_app_asks_for(template: dict[str, Any]) -> None:
    assert tuple(template["variables"]["graphScopes"]) == signin.GRAPH_PERMISSIONS


@pytest.mark.req("FR-SET-01")
def test_template_creates_no_secret(template: dict[str, Any]) -> None:
    text = json.dumps(template).lower()
    for word in ("passwordcredentials", "clientsecret", "listkeys", "securestring"):
        assert word not in text


@pytest.mark.req("FR-SET-01")
def test_button_points_to_this_repository(template: dict[str, Any], repo: RepoPaths) -> None:
    """ひな形のリポジトリの名前が、テンプレート、README のボタンでそろっていること。"""
    name = template["parameters"]["templateRepository"]["defaultValue"]
    assert f"/{name}/releases/" in template["parameters"]["packageUrl"]["defaultValue"]
    owner, repository = name.split("/")
    target = f"raw.githubusercontent.com%2F{owner}%2F{repository}%2Fmain%2Fsetup%2Fazuredeploy.json"
    for readme in ("README.md", "README.ja.md"):
        assert target in (SETUP.parent / readme).read_text(encoding="utf-8"), readme
