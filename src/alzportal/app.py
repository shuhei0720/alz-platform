"""API と、ビルド済みの画面のファイルを返すアプリ。"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from alzkit.arm import ArmError
from alzkit.config import Platform
from alzportal.auth import PRINCIPAL_HEADER, NotSignedIn, Principal, parse_principal
from alzportal.demo import Demo
from alzportal.directory import Directory, Subscription
from alzportal.documents import Library

log = logging.getLogger("alzportal")

# 状態を変えるリクエストに必須のヘッダー。ブラウザーは、別のサイトからこのヘッダーを付けて送れない。
REQUEST_MARK = "x-alzportal-request"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

SECURITY_HEADERS = {
    # 画面のファイルは自分のものだけを読む。図（Mermaid）と React が、要素に直接スタイルを書く。
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


@dataclass(frozen=True)
class Services:
    platform: Platform
    directory: Directory
    library: Library
    static_dir: Path | None = None
    """ビルド済みの画面のファイル。なければ、API だけを返す。"""
    principal_header: Callable[[Request], str | None] = lambda request: request.headers.get(
        PRINCIPAL_HEADER
    )
    """サインインした人の情報の取り出し方。見本のデータでの起動と、手元での起動が差し替える。"""
    demo: Demo | None = None
    """見本のデータで動いているときだけある。役と、基盤の状態を切り替える。"""
    sign_in_enforced: Callable[[], bool] = lambda: True
    """サインインしていないリクエストが、アプリに届く前に止められているか。デプロイ先でだけ確かめる。"""


def current_principal(request: Request) -> Principal:
    services: Services = request.app.state.services
    try:
        return parse_principal(services.principal_header(request))
    except NotSignedIn as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


Signed = Annotated[Principal, Depends(current_principal)]


def create_app(services: Services) -> FastAPI:
    app = FastAPI(title="alzportal", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.services = services

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # 生きているかの確認だけは、いつでも応える。
        if request.url.path != "/healthz" and not await run_in_threadpool(
            services.sign_in_enforced
        ):
            return JSONResponse(
                {"detail": "サインインの設定を確かめられないので、停止しています。"},
                status_code=503,
            )
        if request.method not in SAFE_METHODS and REQUEST_MARK not in request.headers:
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

    if services.demo is not None:
        demo = services.demo

        @app.post("/api/demo/state")
        def set_demo_state(body: dict[str, str]) -> dict[str, str]:
            try:
                demo.set_state(body.get("state", ""))
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            return {"state": body["state"]}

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
