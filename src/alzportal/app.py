"""API と、ビルド済みの画面のファイルを返すアプリ。"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from alzkit.arm import ArmError
from alzkit.config import Platform
from alzportal import demo as demo_data
from alzportal.auth import NotSignedIn, Principal, from_sign_in, parse_principal
from alzportal.demo import Demo
from alzportal.directory import Directory, Subscription
from alzportal.documents import Library
from alzportal.github import (
    INSTALLED,
    LOST,
    NONE,
    PERMISSIONS,
    GitHubApp,
    GitHubError,
    SetupError,
)
from alzportal.pipeline import DEPLOY, DESTROY, Busy, Pipeline
from alzportal.records import RecordsError

log = logging.getLogger("alzportal")

# 状態を変えるリクエストに必須のヘッダー。ブラウザーは、別のサイトからこのヘッダーを付けて送れない。
REQUEST_MARK = "x-alzportal-request"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# GitHub App を作り始めてから、GitHub から戻ってくるまでの間だけ持たせる、当てられない文字列。
# 戻ってきたリクエストが、この人がこの画面から始めたものであることを確かめる。
SETUP_COOKIE = "alzportal_setup"
SETUP_PATH = "/setup/github"

SECURITY_HEADERS = {
    # 画面のファイルは自分のものだけを読む。図（Mermaid）と React が、要素に直接スタイルを書く。
    # フォームの送り先は、自分と GitHub だけ（初期設定で、GitHub App の設定を GitHub へ送る）。
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self' https://github.com"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


@dataclass(frozen=True)
class Services:
    platform: Platform
    directory: Directory
    library: Library
    github: GitHubApp
    pipeline: Pipeline
    static_dir: Path | None = None
    """ビルド済みの画面のファイル。なければ、API だけを返す。"""
    principal_header: Callable[[Request], str | None] = lambda request: from_sign_in(
        request.scope, request.headers
    )
    """サインインした人の情報の取り出し方。見本のデータでの起動と、手元での起動が差し替える。"""
    demo: Demo | None = None
    """見本のデータで動いているときだけある。役と、基盤の状態を切り替える。"""


def current_principal(request: Request) -> Principal:
    services: Services = request.app.state.services
    try:
        return parse_principal(services.principal_header(request))
    except NotSignedIn as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


Signed = Annotated[Principal, Depends(current_principal)]


def current_admin(principal: Signed) -> Principal:
    if not principal.admin:
        raise HTTPException(status_code=403, detail="基盤管理者だけが使えます")
    return principal


Admin = Annotated[Principal, Depends(current_admin)]


def create_app(services: Services) -> FastAPI:
    app = FastAPI(title="alzportal", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.services = services

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # 見本の GitHub の画面へのフォームの送信は、本物と同じく、ヘッダーなしで届く。
        from_form = services.demo is not None and request.url.path.startswith(demo_data.GITHUB_WEB)
        if (
            request.method not in SAFE_METHODS
            and REQUEST_MARK not in request.headers
            and not from_form
        ):
            return JSONResponse({"detail": "このリクエストは受け付けられません"}, status_code=403)
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(ArmError)
    async def azure_failed(request: Request, error: ArmError) -> JSONResponse:
        # 詳細は利用者に返さない。リソース ID などが入っているため。
        log.error("Azure の読み取りに失敗: %s", error)
        return JSONResponse(
            {"detail": "Azure から読み取れませんでした。少し待って、もう一度試してください。"},
            status_code=502,
        )

    @app.exception_handler(GitHubError)
    async def github_failed(request: Request, error: GitHubError) -> JSONResponse:
        # 何が起きたかは、github.py が記録に書いている。
        return JSONResponse(
            {"detail": "GitHub を操作できませんでした。少し待って、もう一度試してください。"},
            status_code=502,
        )

    @app.exception_handler(RecordsError)
    async def records_failed(request: Request, error: RecordsError) -> JSONResponse:
        log.error("記録の読み書きに失敗: %s", error)
        detail = "操作の記録を残せなかったので、何もしていません。少し待って、試してください。"
        return JSONResponse({"detail": detail}, status_code=502)

    def operation() -> dict[str, str] | None:
        """いま動いている、基盤のデプロイか削除。"""
        if services.github.status().state != INSTALLED:
            return None
        try:
            run = services.pipeline.current()
        except GitHubError:
            # GitHub に聞けない間も、ほかの画面は見せる。
            return None
        return {"action": run.action, "state": run.state} if run else None

    def start(principal: Principal, action: str, confirm: str = "") -> dict[str, Any]:
        if services.github.status().state != INSTALLED:
            raise HTTPException(status_code=409, detail="先に、初期設定を済ませてください。")
        try:
            return asdict(services.pipeline.start(principal, action, confirm))
        except Busy as busy:
            raise HTTPException(status_code=409, detail=str(busy)) from None

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/session")
    def session(principal: Signed, request: Request) -> dict[str, Any]:
        platform = services.platform
        return {
            "user": {"name": principal.name, "email": principal.email, "admin": principal.admin},
            "platform": {
                "name": platform.root_display_name,
                "root_id": platform.root_id,
                "profile": platform.profile,
                "deployed": services.directory.deployed(),
                "repository": f"{platform.github.owner}/{platform.github.repository}",
                # 初期設定（GitHub App）が済んでいるか。済むまで、申請と基盤のデプロイは使えない。
                "github_app": services.github.status().state,
                # 基盤のデプロイか削除が動いている間は、その種類。申請は止める。
                "operation": operation(),
            },
            "demo": services.demo.describe(request) if services.demo else None,
        }

    @app.get("/api/subscriptions")
    def subscriptions(principal: Signed) -> list[dict[str, Any]]:
        return [_subscription(item) for item in services.directory.visible_to(principal)]

    @app.get("/api/docs")
    def documents(principal: Signed) -> list[dict[str, Any]]:
        return services.library.index()

    @app.get("/api/docs/search")
    def search_documents(principal: Signed, q: str = "") -> list[dict[str, Any]]:
        return services.library.search(q)

    @app.get("/api/docs/{document_id}")
    def document(principal: Signed, document_id: str) -> dict[str, Any]:
        entry = services.library.get(document_id)
        if entry is None:
            raise HTTPException(status_code=404, detail="文書が見つかりません")
        return {**entry.summary(), "markdown": entry.body}

    @app.get("/api/setup")
    def setup(principal: Admin) -> dict[str, Any]:
        permissions = [
            {"name": name, "access": access, "purpose": purpose}
            for name, (access, purpose) in PERMISSIONS.items()
        ]
        return {**asdict(services.github.status(fresh=True)), "permissions": permissions}

    @app.post("/api/setup/github-app")
    def start_github_app(principal: Admin, response: Response) -> dict[str, Any]:
        # 使える App があるのに作ると、鍵が新しい App のものに置き換わり、前の App が宙に浮く。
        if services.github.status(fresh=True).state not in (NONE, LOST):
            detail = "GitHub App は、すでにあるか、いまは確かめられません。読み込み直してください。"
            raise HTTPException(status_code=409, detail=detail)
        state = secrets.token_urlsafe(32)
        response.set_cookie(
            SETUP_COOKIE,
            state,
            # GitHub が決めている、作成を終えるまでの制限時間（1 時間）と同じ。
            max_age=3600,
            path=SETUP_PATH,
            httponly=True,
            # GitHub から戻ってくるとき（別のサイトからの画面の移動）にも、送られる。
            samesite="lax",
            secure=services.demo is None,
        )
        return services.github.registration(state)

    @app.get(f"{SETUP_PATH}/callback", include_in_schema=False)
    def finish_github_app(
        principal: Admin, request: Request, code: str = "", state: str = ""
    ) -> RedirectResponse:
        """GitHub が、App を作った基盤管理者を戻してくる場所。結果は、管理の画面に出す。"""
        expected = request.cookies.get(SETUP_COOKIE, "")
        failed = ""
        if not expected or not secrets.compare_digest(expected.encode(), state.encode()):
            failed = "state"
        else:
            try:
                services.github.complete(code)
            except SetupError as error:
                failed = error.reason
        response = RedirectResponse(f"/admin?setup={failed or 'created'}", status_code=303)
        response.delete_cookie(SETUP_COOKIE, path=SETUP_PATH)
        return response

    @app.get("/api/platform/pipeline")
    def pipeline(principal: Admin) -> dict[str, Any]:
        """基盤のパイプラインの履歴と、いまの（なければ最後の）デプロイか削除の進み具合。"""
        if services.github.status().state != INSTALLED:
            return {"runs": [], "shown": None}
        shown = services.pipeline.shown()
        steps = [asdict(step) for step in services.pipeline.steps(shown)] if shown else []
        return {
            "runs": [asdict(run) for run in services.pipeline.runs()],
            "shown": {**asdict(shown), "steps": steps} if shown else None,
        }

    @app.post("/api/platform/deploy")
    def deploy(principal: Admin) -> dict[str, Any]:
        return start(principal, DEPLOY)

    @app.post("/api/platform/destroy")
    def destroy(principal: Admin, body: dict[str, str]) -> dict[str, Any]:
        # ワークフローも同じ確認をする。ここでは、打ち間違いを、起動する前に返す。
        root_id = services.platform.root_id
        if body.get("confirm") != root_id:
            detail = "確認の入力が、最上位の管理グループ ID と合っていません。"
            raise HTTPException(status_code=400, detail=detail)
        return start(principal, DESTROY, root_id)

    if services.demo is not None:
        demo = services.demo

        @app.post("/api/demo/state")
        def set_demo_state(body: dict[str, str]) -> dict[str, str]:
            try:
                demo.set_state(body.get("state", ""))
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            return {"state": body["state"]}

        # GitHub の画面の代わり。本物では、基盤管理者が GitHub の画面で確かめてから、戻ってくる。
        @app.post(f"{demo_data.GITHUB_WEB}/settings/apps/new", include_in_schema=False)
        def demo_create_app(state: str = "") -> RedirectResponse:
            code = demo_data.DemoGitHub.CODE
            return RedirectResponse(f"{SETUP_PATH}/callback?code={code}&state={state}", 303)

        @app.get(f"{demo_data.GITHUB_WEB}/apps/{{slug}}/installations/new", include_in_schema=False)
        def demo_install_app(slug: str) -> RedirectResponse:
            demo.github.installed = True
            return RedirectResponse("/admin?setup_action=install", 303)

    @app.get("/api/{rest:path}", include_in_schema=False)
    def unknown_api(rest: str) -> None:
        raise HTTPException(status_code=404, detail="見つかりません")

    if services.static_dir is not None:
        _serve_screens(app, services.static_dir)
    return app


def _subscription(item: Subscription) -> dict[str, Any]:
    return {**asdict(item), "can_request": item.can_request}


def _serve_screens(app: FastAPI, static_dir: Path) -> None:
    """ビルド済みの画面を返す。画面の中の URL（/docs/… など）は、すべて同じ index.html を返す。"""
    index = static_dir / "index.html"
    app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def screen(path: str) -> FileResponse:
        candidate = (static_dir / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(static_dir.resolve()):
            return FileResponse(candidate)
        # 画面の本体は、覚えさせない。新しい版を配ったら、次の表示から新しいファイルを読ませる。
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
