"""見本のデータ。Azure にも GitHub にもつながずに、初期設定の画面を最後まで動かす。

    python -m alzsetup --demo

画面のテスト（tests/e2e/test_setup.py）と、文書の画面の写しに使う。
"""

from __future__ import annotations

import io
import json
import os
import re
import tarfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from alzkit import config
from alzkit.arm import ArmWriter
from alzkit.config import Platform
from alzkit.graph import GraphClient
from alzkit.paths import RepoPaths, find_repo_root
from alzkit.seed import CREATE, DELETE, BillingRoleRefused, Change, Result
from alzsetup.repository import Hub
from alzsetup.signin import Person, Token
from alzsetup.web import Services, create_app

PACE = float(os.environ.get("ALZSETUP_DEMO_PACE", "1"))
"""見本の進む速さ。1 なら、全部で 30 秒ほど。"""
CASE = os.environ.get("ALZSETUP_DEMO_CASE", "")
"""何もないテナントのほかに、見本にする場面。

- installed: 常設部分が、すでにある。片付けの画面が出る
- protected: リポジトリの `main` が、保護されている。PR を作る画面へ案内する
- refused: 選んだ請求先で、ロールを割り当てられない。設定を選び直す
"""

TENANT = "11111111-2222-4333-8444-555555555555"
PERSON = Person(
    "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee", "見本 管理者", "admin@contoso.onmicrosoft.com"
)
OWNER, OWNER_ID = "contoso-sample", 4242
REPOSITORY, REPOSITORY_ID = "alz-platform", 987654
GITHUB_WEB = "/demo/github"
SUBSCRIPTIONS = {
    f"{digit * 8}-0000-4000-8000-000000000000": name
    for digit, name in (
        ("1", "contoso-management"),
        ("2", "contoso-connectivity"),
        ("3", "contoso-security"),
        ("4", "contoso-portal"),
        ("5", "contoso-sales"),
    )
}
REGIONS = (
    ("japaneast", "Japan East", "japanwest"),
    ("japanwest", "Japan West", "japaneast"),
    ("southeastasia", "Southeast Asia", "eastasia"),
    ("eastasia", "East Asia", "southeastasia"),
)
BILLING = "/providers/Microsoft.Billing/billingAccounts/sample"
SECTION = f"{BILLING}/billingProfiles/sample/invoiceSections/sample"
SEEDED = (
    "リソースグループ rg-alz-control-jpe",
    "state 用のストレージアカウント",
    "CI 用の ID id-alz-cicd-plan",
    "CI 用の ID id-alz-cicd-bootstrap",
    "最上位の管理グループ alz",
    "ポータル用のストレージアカウント",
    "キーコンテナー",
    "Container Apps の環境",
    "ポータルのサインイン用のアプリ登録",
    "エージェントの置き場所",
)
REMOVED = (
    "ストレージアカウントを削除させないポリシーの割り当て",
    "id-alz-cicd-plan へのロールの割り当て",
    "ポータルのサインイン用のアプリ登録",
    "独自のロールの定義",
    "最上位の管理グループ",
    "ポータルのリソースグループ",
    "常設部分のリソースグループ（state、CI 用の ID）",
)
REQUIRED = ("config", "schemas", "lib", "src/alzkit")


class DemoSignIn:
    """押すだけでサインインできる、見本のサインイン。"""

    def __init__(self) -> None:
        self.person: Person | None = None

    def start(self, _: str = "") -> str:
        return "/signin/callback?state=demo&code=demo"

    def finish(self, _: str, __: str) -> Person:
        self.person = PERSON
        return PERSON

    def forget_tokens(self) -> None: ...

    def get_token(self, *_: str, **__: Any) -> Token:
        return Token("demo", 2**62)


class DemoAzure:
    """読むものだけを持つ、見本の Azure。書き込みは、受け取るだけ。"""

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._answer)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method in ("PUT", "DELETE"):
            return httpx.Response(200, json={})
        if path.endswith("/Microsoft.ResourceGraph/resources"):
            return httpx.Response(200, json={"data": _groups(json.loads(request.content))})
        if path == "/subscriptions":
            return _list(
                [
                    {"subscriptionId": key, "displayName": name, "state": "Enabled"}
                    for key, name in SUBSCRIPTIONS.items()
                ]
            )
        if path.endswith("/locations"):
            return _list(
                [
                    {
                        "name": name,
                        "displayName": title,
                        "metadata": {"regionType": "Physical", "pairedRegion": [{"name": paired}]},
                        "availabilityZoneMappings": [{"logicalZone": "1"}],
                    }
                    for name, title, paired in REGIONS
                ]
            )
        if path.endswith("/billingAccounts"):
            properties = {"agreementType": "MicrosoftCustomerAgreement", "displayName": "Contoso"}
            return _list([{"id": BILLING, "properties": properties}])
        if path.endswith("/listInvoiceSectionsWithCreateSubscriptionPermission"):
            return _list(
                [
                    {
                        "invoiceSectionId": SECTION,
                        "billingProfileDisplayName": "Contoso",
                        "invoiceSectionDisplayName": "IT",
                    }
                ]
            )
        if path.endswith("/roleAssignments"):
            role = "/providers/Microsoft.Authorization/roleDefinitions/"
            role += "8e3af657-a8ff-443c-a75c-2fe8c4bcb635"
            properties = {
                "roleDefinitionId": role,
                "principalId": PERSON.object_id,
                "scope": "/",
            }
            return _list([{"id": f"{path}/sample", "properties": properties}])
        return httpx.Response(200, json={})


def _groups(body: dict[str, Any]) -> list[dict[str, Any]]:
    """リソースグループの検索の答え。常設部分と、消し忘れたログの保管。"""
    if CASE != "installed":
        return []
    names = ["rg-alz-control-jpe"]
    if "startswith" in body["query"]:
        names += ["rg-alz-archive-jpe"]
    place = {"location": "japaneast", "subscriptionId": list(SUBSCRIPTIONS)[3], "tenantId": TENANT}
    return [{"name": name, **place} for name in names]


class DemoGraph:
    def transport(self) -> httpx.MockTransport:
        domain = {"name": "contoso.onmicrosoft.com", "isDefault": True, "capabilities": "Email"}
        return httpx.MockTransport(lambda _: _list([{"verifiedDomains": [domain]}]))


class DemoGitHub:
    """見本の GitHub。API と、App を作る画面と入れる画面。"""

    def __init__(self, root: Path, *, pace: float) -> None:
        self._root = root
        self._pace = pace
        self.installed = False
        self.merged = False
        self.committed: dict[str, Any] | None = None
        self._started = 0.0

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._answer)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        repository = f"/repos/{OWNER}/{REPOSITORY}"
        owner = {"login": OWNER, "id": OWNER_ID, "type": "User"}
        if path.startswith("/app-manifests/"):
            app = {"id": 1, "slug": "alz-portal-sample", "owner": owner, "pem": _pem()}
            return httpx.Response(201, json=app)
        if path == "/app/installations":
            return httpx.Response(200, json=[{"id": 1}] if self.installed else [])
        if path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": "demo"})
        if path == "/installation/repositories":
            item = {"id": REPOSITORY_ID, "name": REPOSITORY, "owner": owner}
            return httpx.Response(200, json={"repositories": [item]})
        rest = path.removeprefix(repository)
        if rest == "/installation":
            return httpx.Response(200, json={"id": 1})
        if rest == "/tarball/main":
            return httpx.Response(200, content=self._archive())
        if rest == "/git/ref/heads/main":
            return httpx.Response(200, json={"object": {"sha": "a" * 40}})
        if rest.startswith("/git/commits/"):
            return httpx.Response(200, json={"tree": {"sha": "b" * 40}})
        if rest == "/git/trees":
            self.committed = json.loads(request.content)
            return httpx.Response(201, json={"sha": "c" * 40})
        if rest == "/git/commits":
            return httpx.Response(201, json={"sha": "d" * 40})
        if rest == "/git/refs/heads/main" and CASE == "protected":
            return httpx.Response(409, json={"message": "Repository rule violations found"})
        if rest == "/git/refs/heads/main":
            self._started = time.monotonic()
            return httpx.Response(200, json={})
        if rest == "/git/refs":
            return httpx.Response(201, json={})
        if rest == "/pulls":
            pull = {"merged_at": "2026-12-24T00:00:00Z", "merge_commit_sha": "d" * 40}
            return httpx.Response(200, json=[pull] if self.merged else [])
        if rest == "/actions/runs":
            return httpx.Response(200, json={"workflow_runs": self._runs()})
        return httpx.Response(404, json={"message": "Not Found"})

    def _runs(self) -> list[dict[str, Any]]:
        """2 本のパイプラインが、時間をずらして終わる。"""
        passed = time.monotonic() - self._started
        return [
            {
                "id": number,
                "name": name,
                "event": "push",
                "html_url": f"https://github.com/{OWNER}/{REPOSITORY}/actions",
                "status": "completed" if passed > seconds * self._pace else "in_progress",
                "conclusion": "success" if passed > seconds * self._pace else None,
            }
            for number, (name, seconds) in enumerate((("Landing zone", 6), ("Portal", 12)), 1)
        ]

    def _archive(self) -> bytes:
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w:gz") as archive:
            for name in REQUIRED:
                archive.add(
                    self._root / name,
                    f"sample/{name}",
                    filter=lambda item: None if "__pycache__" in item.name else item,
                )
        return output.getvalue()

    def screens(self, app: FastAPI) -> None:
        """GitHub の画面の代わり。"""

        @app.post(GITHUB_WEB + "/settings/apps/new")
        async def create(request: Request, state: str = "") -> HTMLResponse:
            manifest = json.loads(parse_qs((await request.body()).decode())["manifest"][0])
            back = f"{manifest['redirect_url']}?code=demo&state={state}"
            name = re.sub(r"[^\w-]", "", manifest["name"])
            return _screen(f"Create GitHub App: {name}", "Create GitHub App", back)

        @app.get(GITHUB_WEB + "/apps/{slug}/installations/new")
        def install(slug: str) -> HTMLResponse:
            name = re.sub(r"[^\w-]", "", slug)
            return _screen(f"Install {name}", "Install", f"{GITHUB_WEB}/installed")

        @app.get(GITHUB_WEB + "/{owner}/{name}/compare/{branches:path}")
        def compare(owner: str, name: str, branches: str) -> HTMLResponse:
            return _screen("Open a pull request", "Merge pull request", f"{GITHUB_WEB}/merged")

        @app.get(GITHUB_WEB + "/merged")
        def merged() -> HTMLResponse:
            self.merged = True
            self._started = time.monotonic()
            return _screen("Merged", "Close", "/")

        @app.get(GITHUB_WEB + "/installed")
        def installed() -> Response:
            self.installed = True
            return RedirectResponse("/github/installed")


def seeding(
    platform: Platform,
    _: ArmWriter,
    __: GraphClient,
    *,
    report: Callable[[Change], None],
    sleep: Callable[[float], None],
    billing_scope: str | None = None,
    **___: Any,
) -> Result:
    """見本の種まき。何も作らずに、作ったことにする。"""
    if billing_scope and CASE == "refused":
        raise BillingRoleRefused("403")
    for title in SEEDED:
        report(Change(CREATE, title, ""))
        sleep(PACE / 2)
    return Result(
        client_ids={"plan": "99999999-0000-4000-8000-000000000001"},
        portal_client_id="99999999-0000-4000-8000-000000000002",
        portal_hostname=f"ca-{platform.root_id}-portal.sample.example.com",
    )


def removing(
    _: Platform,
    __: ArmWriter,
    ___: GraphClient,
    *,
    report: Callable[[Change], None],
    sleep: Callable[[float], None],
    **____: Any,
) -> Result:
    """見本の片付け。何も消さずに、消したことにする。"""
    for title in REMOVED:
        report(Change(DELETE, title, ""))
        sleep(PACE / 2)
    return Result()


def create(url: str) -> FastAPI:
    root = Path(os.environ.get("ALZPORTAL_REPO") or find_repo_root(Path(__file__).parent))
    sign_in, hub = DemoSignIn(), DemoGitHub(root, pace=PACE)
    azure, graph = DemoAzure(), DemoGraph()
    static = Path(__file__).parent / "static"
    app = create_app(
        Services(
            sign_in=sign_in,
            hub=Hub(url, web_url=GITHUB_WEB, transport=hub.transport(), sleep=_wait),
            tenant_id=TENANT,
            template="shuhei0720/alz-platform",
            static_dir=static if (static / "setup.html").is_file() else None,
            connect=lambda: ArmWriter(sign_in, transport=azure.transport()),
            graph=GraphClient(sign_in, transport=graph.transport()),
            own_credential=sign_in,
            own_principal_id="99999999-0000-4000-8000-000000000003",
            base=config.load(RepoPaths(root).config),
            remove_self=lambda: None,
            secure=False,
            demo=True,
            vault_transport=httpx.MockTransport(lambda _: httpx.Response(200, json={})),
            portal_transport=httpx.MockTransport(lambda _: httpx.Response(200)),
            seeding=seeding,
            removing=removing,
            sleep=_wait,
        )
    )
    hub.screens(app)
    return app


def _wait(seconds: float) -> None:
    """待つ時間を縮める。10 秒ごとの確かめが、1 秒ごとになる。"""
    time.sleep(min(seconds, 1.0) * PACE)


def _pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption()
    ).decode()


def _list(items: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(200, json={"value": items})


def _screen(title: str, button: str, target: str) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><link rel='icon' href='data:,'><title>{title}</title><h1>{title}</h1>"
        f"<p>GitHub（見本）</p><p><a href='{target}'>{button}</a></p>"
    )
