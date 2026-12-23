"""画面の受け口。API と、ビルド済みの画面のファイルを返す。

使う人は 1 人だけ（ボタンを押した人）。サインインすると、当てられない文字列をクッキーで持たせ、
以降のリクエストは、それを持つものだけを受け付ける。
"""

from __future__ import annotations

import logging
import re
import secrets
import shutil
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Any

import httpx
from azure.core.exceptions import AzureError
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from alzkit import config, dns, naming, seed, unseed
from alzkit.arm import ArmError, ArmWriter, TokenCredential
from alzkit.config import Platform
from alzkit.graph import GraphClient, GraphError
from alzkit.paths import RepoPaths
from alzportal import i18n
from alzportal.app import REQUEST_MARK, SAFE_METHODS, SECURITY_HEADERS
from alzportal.github import GitHubError, SetupError
from alzportal.i18n import t
from alzsetup import azure, run, settings
from alzsetup.azure import RootAccess
from alzsetup.repository import Hub
from alzsetup.run import Removal, Runner, Work
from alzsetup.settings import Answers
from alzsetup.signin import ConsentNeeded, Person, SignIn, SignInError

log = logging.getLogger("alzsetup")

SESSION_COOKIE = "alzsetup_session"
STATE_COOKIE = "alzsetup_state"
ORGANIZATION = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
ANSWER_LIMIT = 200


class AnswersBody(BaseModel):
    root_id: str = Field(max_length=ANSWER_LIMIT)
    root_display_name: str = Field(max_length=ANSWER_LIMIT)
    subscriptions: dict[str, str] = Field(max_length=10)
    regions: list[dict[str, str]] = Field(min_length=1, max_length=2)
    contacts: list[str] = Field(max_length=10)
    budgets: dict[str, int] = Field(max_length=10)
    user_domain: str = Field("", max_length=253)
    billing_scope: str = Field("", max_length=500)


class OrganizationBody(BaseModel):
    organization: str = Field("", max_length=39)


class RepositoryBody(BaseModel):
    id: int


class RemovalBody(BaseModel):
    id: str = Field(max_length=500)
    confirm: str = Field(max_length=ANSWER_LIMIT)


@dataclass
class Services:
    sign_in: SignIn
    hub: Hub
    tenant_id: str
    template: str
    """ひな形のリポジトリ（`<所有者>/<名前>`）。"""
    static_dir: Path | None
    connect: Callable[[], ArmWriter]
    """サインインした人として、新しいトークンで Azure につなぐ。"""
    graph: GraphClient
    own_credential: TokenCredential
    own_principal_id: str
    base: Platform
    """常設部分を探すときの、元の設定（`unseed.installed`）。"""
    remove_self: Callable[[], None]
    """このアプリ自身を消す（アプリの登録と、リソースグループ）。"""
    secure: bool = True
    """クッキーを https だけで送るか。手元の見本では、False。"""
    demo: bool = False
    vault_transport: httpx.BaseTransport | None = None
    portal_transport: httpx.BaseTransport | None = None
    seeding: Callable[..., seed.Result] = seed.run
    removing: Callable[..., seed.Result] = unseed.run
    sleep: Callable[[float], None] = time.sleep


class Setup:
    """画面のどこまで進んでいるか。1 人分だけを、メモリーに持つ。"""

    def __init__(self, services: Services) -> None:
        self.services = services
        self.lock = threading.RLock()
        self.session = ""
        self.source: RepoPaths | None = None
        self.own = False
        self.seeded = False
        """選んだリポジトリの常設部分が、もう Azure にある。"""
        self.answers: Answers | None = None
        """前に実行した答え。設定を選び直すとき、ここから始める。"""
        self.access: RootAccess | None = None
        self.runner: Runner | None = None
        self.removal: Removal | None = None
        self.finished = False
        self._work = Path(tempfile.mkdtemp(prefix="alzsetup-"))

    def signed_in(self) -> str:
        self.session = secrets.token_urlsafe(32)
        return self.session

    def forget_repository(self) -> None:
        self.source = self.answers = self.runner = None

    def root_access(self) -> RootAccess:
        """作業の間の権限。前の作業で外せなかったものも、次の作業の終わりに外せるように、使い回す。"""
        if self.access is None:
            services = self.services
            self.access = RootAccess(
                services.connect, self.person().object_id, sleep=services.sleep
            )
        return self.access

    def person(self) -> Person:
        person = self.services.sign_in.person
        if person is None:
            raise HTTPException(401, t("サインインしてください", "Sign in first"))
        return person

    def begin(self) -> None:
        """新しい作業を始められるか。止まった作業は、捨てて始め直せる。"""
        self.person()
        if self.work and self.work.progress.state != run.FAILED:
            raise HTTPException(409, t("もう始まっています", "Already started"))
        self.runner = self.removal = None

    def state(self) -> dict[str, Any]:
        services = self.services
        person: Person | None = services.sign_in.person
        app = services.hub.app
        repository = services.hub.repository if self.source else None
        return {
            "person": person and {"name": person.name, "account": person.account},
            "template": services.template,
            "app": app and asdict(app),
            "repository": repository
            and {
                "name": f"{repository.owner}/{repository.repository}",
                "url": f"{services.hub.web_url}/{repository.owner}/{repository.repository}",
                "own": self.own,
            },
            "run": self.runner and run.describe(self.runner.progress),
            "removal": self.removal
            and {
                "root_id": self.removal.platform.root_id,
                "run": run.describe(self.removal.progress),
            },
            "finished": self.finished,
            "demo": services.demo,
        }

    @property
    def work(self) -> Work | None:
        """進めている作業。初期設定か、片付けの、どちらか 1 つ。"""
        return self.runner or self.removal

    def installed(self) -> list[dict[str, Any]]:
        """このテナントにすでにある、常設部分。サインインした人に見えるものだけ。"""
        with self.services.connect() as arm:
            found = unseed.installed(arm, self.services.base)
            names = {item["id"]: item["name"] for item in azure.subscriptions(arm)} if found else {}
            return [
                {
                    "id": naming.control_plane(platform).resource_group_id,
                    "root_id": platform.root_id,
                    "subscription": names.get(platform.control_plane_subscription_id, ""),
                    "remaining": unseed.remaining(arm, platform),
                }
                for platform in found
            ]

    def remove(self, group_id: str, confirm: str) -> None:
        """常設部分を、全部消し始める。"""
        services = self.services
        with services.connect() as arm:
            found = {
                naming.control_plane(platform).resource_group_id: platform
                for platform in unseed.installed(arm, services.base)
            }
        platform = found.get(group_id)
        if platform is None:
            raise HTTPException(404, t("見つかりません", "Not found"))
        if confirm != platform.root_id:
            raise HTTPException(422, t("ID が違います", "The ID does not match"))
        self.removal = Removal(
            platform,
            access=self.root_access(),
            connect=services.connect,
            graph=services.graph,
            removing=services.removing,
            sleep=services.sleep,
        )
        self.removal.start()

    def choose(self, repository_id: int) -> None:
        """App を入れたリポジトリを 1 つ選び、中身を読む。"""
        hub = self.services.hub
        found = [item for item in hub.repositories() if item.repository_id == repository_id]
        if not found:
            raise HTTPException(404, t("リポジトリがありません", "The repository does not exist"))
        # 選べないものだったときに、前に選んだものと、取り違えないようにする。
        self.forget_repository()
        directory = Path(tempfile.mkdtemp(dir=self._work))
        hub.choose(found[0])
        paths = RepoPaths(hub.download(directory))
        if not (paths.config / "platform.yaml").is_file():
            raise HTTPException(
                422,
                t(
                    "このリポジトリは、ひな形から作ったものではありません",
                    "This repository was not created from the template",
                ),
            )
        if settings.mismatched(paths):
            raise HTTPException(
                422,
                t(
                    "このリポジトリは、初期設定アプリと版が違います。いまのひな形から作り直すか、"
                    "ひな形の最新の内容を取り込んでください",
                    "This repository and the setup app are at different versions. Create the "
                    "repository again from the current template, or bring in its latest content",
                ),
            )
        self.own = settings.is_own(paths, found[0])
        self.seeded = self.own and self._seeded(paths)
        self.source = paths

    def _seeded(self, paths: RepoPaths) -> bool:
        group = naming.control_plane(config.load(paths.config)).resource_group_id
        with self.services.connect() as arm:
            return arm.get_or_none(group, seed.RESOURCE_GROUP_API) is not None

    def options(self) -> dict[str, Any]:
        """設定の画面で選ぶものと、最初の値。"""
        services = self.services
        assert self.source
        person = self.person()
        with services.connect() as arm:
            subscriptions = azure.subscriptions(arm)
            regions = (
                azure.regions(
                    arm, subscriptions[0]["id"], set(dns.region_codes(self.source.config))
                )
                if subscriptions
                else []
            )
            scopes = azure.billing_scopes(arm)
            platform = config.load(self.source.config)
            scope = (
                seed.billing_scope_of(platform, arm)
                if self.seeded and platform.new_subscriptions
                else None
            )
        if scope and scope not in {item["id"] for item in scopes}:
            scopes.append({"id": scope, "name": t("いまの請求先", "The current billing scope")})
        found = settings.current_answers(self.source) | {"billing_scope": scope or ""}
        if not self.own:
            # 元の環境のサブスクリプションと連絡先は、出さない。
            names = [item["name"] for item in regions if item["primary"]]
            first = next((name for name in ("japaneast", *names) if name in names), "")
            found |= {
                "subscriptions": dict.fromkeys(settings.ROLES, ""),
                "regions": [{"name": first, "address_space": "10.10.0.0/16"}],
                "contacts": [person.account] if "@" in person.account else [],
                "user_domain": "",
            }
        return {
            "subscriptions": subscriptions,
            "regions": regions,
            "billing_scopes": scopes,
            "domains": azure.domains(services.graph),
            "answers": asdict(self.answers) if self.answers else found,
        }

    def check(self, answers: Answers) -> tuple[settings.Edited, list[settings.Fault]]:
        services = self.services
        repository = services.hub.repository
        assert self.source and repository
        if answers.billing_scope and not seed.BILLING_SCOPE.match(answers.billing_scope):
            return settings.Edited({}), [
                settings.Fault("billing_scope", t("選んでください", "Choose one"))
            ]
        if faults := settings.missing(answers):
            return settings.Edited({}), faults
        edited = settings.edit(
            self.source,
            answers,
            tenant_id=services.tenant_id,
            repository=repository,
            seeded=self.seeded,
        )
        with tempfile.TemporaryDirectory(dir=self._work) as directory:
            paths, _ = settings.write(self.source, edited, Path(directory))
            return edited, settings.check(paths, answers)

    def start(self, answers: Answers) -> list[settings.Fault]:
        services = self.services
        edited, faults = self.check(answers)
        if faults:
            return faults
        assert self.source
        self.answers = answers
        self.runner = Runner(
            hub=services.hub,
            source=self.source,
            directory=Path(tempfile.mkdtemp(dir=self._work)),
            edited=edited,
            answers=answers,
            access=self.root_access(),
            connect=services.connect,
            graph=services.graph,
            own_credential=services.own_credential,
            own_principal_id=services.own_principal_id,
            vault_transport=services.vault_transport,
            portal_transport=services.portal_transport,
            seeding=services.seeding,
            sleep=services.sleep,
        )
        self.runner.start()
        return []

    def finish(self) -> None:
        self.services.remove_self()
        self.finished = True
        shutil.rmtree(self._work, ignore_errors=True)


def _setup(request: Request) -> Setup:
    setup: Setup = request.app.state.setup
    given = request.cookies.get(SESSION_COOKIE, "")
    if not setup.session or not secrets.compare_digest(given, setup.session):
        raise HTTPException(401, t("サインインしてください", "Sign in first"))
    return setup


Signed = Annotated[Setup, Depends(_setup)]


def _with_repository(setup: Signed) -> Setup:
    if setup.source is None:
        raise HTTPException(409, t("先に、リポジトリを選んでください", "Choose a repository first"))
    return setup


Ready = Annotated[Setup, Depends(_with_repository)]


def create_app(services: Services) -> FastAPI:
    app = FastAPI(title="alzsetup", docs_url=None, redoc_url=None, openapi_url=None)
    setup = Setup(services)
    app.state.setup = setup

    def cookie(response: Response, name: str, value: str) -> None:
        response.set_cookie(
            name, value, max_age=12 * 3600, httponly=True, secure=services.secure, samesite="lax"
        )

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        with i18n.using(i18n.parse(request.headers.get("accept-language"))):
            if (
                request.method not in SAFE_METHODS
                and REQUEST_MARK not in request.headers
                and not services.demo
            ):
                return JSONResponse({"detail": "refused"}, status_code=403)
            response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ArmError)
    @app.exception_handler(GraphError)
    @app.exception_handler(GitHubError)
    @app.exception_handler(SetupError)
    @app.exception_handler(SignInError)
    @app.exception_handler(AzureError)
    @app.exception_handler(httpx.HTTPError)
    async def failed(_: Request, error: Exception) -> JSONResponse:
        log.warning("できなかった: %s", type(error).__name__)
        return JSONResponse({"detail": _explain(error)}, status_code=502)

    # --- サインイン ---------------------------------------------------------

    @app.get("/signin")
    def sign_in() -> Response:
        return RedirectResponse(services.sign_in.start())

    @app.get("/signin/callback")
    def signed_in(state: str = "", code: str = "", error: str = "") -> Response:
        if error or not code:
            return RedirectResponse("/?problem=signin")
        try:
            services.sign_in.finish(state, code)
        except ConsentNeeded as needed:
            return RedirectResponse(services.sign_in.start(needed.scopes))
        except SignInError as problem:
            log.warning("サインインできない: %s", problem)
            return RedirectResponse(f"/?problem=signin-{problem.reason}")
        response = RedirectResponse("/")
        cookie(response, SESSION_COOKIE, setup.signed_in())
        return response

    @app.get("/api/state")
    def state(request: Request) -> dict[str, Any]:
        try:
            return _setup(request).state()
        except HTTPException:
            return {"person": None, "demo": services.demo, "finished": setup.finished}

    # --- リポジトリ ---------------------------------------------------------

    @app.post("/api/github/app")
    def register(setup: Signed, body: OrganizationBody, response: Response) -> dict[str, Any]:
        if body.organization and not ORGANIZATION.fullmatch(body.organization):
            raise HTTPException(422, t("組織の名前の形が違います", "Not a valid organization name"))
        setup.begin()
        state = secrets.token_urlsafe(32)
        cookie(response, STATE_COOKIE, state)
        return services.hub.registration(state, body.organization)

    @app.get("/github/callback")
    def created(request: Request, setup: Signed, code: str = "", state: str = "") -> Response:
        expected = request.cookies.get(STATE_COOKIE, "")
        if not expected or not secrets.compare_digest(expected, state):
            return RedirectResponse("/?problem=github-state")
        try:
            services.hub.created(code)
        except SetupError as problem:
            return RedirectResponse(f"/?problem=github-{problem.reason}")
        with setup.lock:
            setup.begin()
            setup.forget_repository()
        response = RedirectResponse("/")
        response.delete_cookie(STATE_COOKIE)
        return response

    @app.get("/github/installed")
    def installed() -> Response:
        return RedirectResponse("/")

    @app.get("/api/repositories")
    def repositories(_: Signed) -> list[dict[str, Any]]:
        return [
            {"id": item.repository_id, "name": f"{item.owner}/{item.repository}"}
            for item in services.hub.repositories()
        ]

    @app.post("/api/repository")
    def choose(setup: Signed, body: RepositoryBody) -> dict[str, Any]:
        with setup.lock:
            setup.begin()
            setup.choose(body.id)
        return setup.state()

    # --- 設定と実行 ---------------------------------------------------------

    @app.get("/api/options")
    def options(setup: Ready) -> dict[str, Any]:
        return setup.options()

    @app.post("/api/check")
    def check(setup: Ready, body: AnswersBody) -> dict[str, Any]:
        edited, faults = setup.check(Answers(**body.model_dump()))
        return {"faults": [asdict(fault) for fault in faults], "removed": edited.removed}

    @app.post("/api/run")
    def start(setup: Ready, body: AnswersBody) -> dict[str, Any]:
        with setup.lock:
            setup.begin()
            faults = setup.start(Answers(**body.model_dump()))
        return {"faults": [asdict(fault) for fault in faults]}

    @app.get("/api/installed")
    def existing(setup: Signed) -> list[dict[str, Any]]:
        return setup.installed()

    @app.post("/api/removal")
    def remove(setup: Signed, body: RemovalBody) -> dict[str, Any]:
        with setup.lock:
            setup.begin()
            setup.remove(body.id, body.confirm)
        return setup.state()

    @app.post("/api/change")
    def change(setup: Signed) -> dict[str, Any]:
        """止まった作業を捨てて、設定を選び直す。"""
        with setup.lock:
            setup.begin()
        return setup.state()

    @app.post("/api/retry")
    def retry(setup: Signed) -> dict[str, Any]:
        with setup.lock:
            setup.person()
            if setup.work is None or setup.work.progress.state != run.FAILED:
                raise HTTPException(409, t("止まっていません", "Nothing has stopped"))
            setup.work.start()
        return setup.state()

    @app.post("/api/finish")
    def finish(setup: Signed) -> dict[str, Any]:
        with setup.lock:
            if setup.work is None or setup.work.progress.state != run.DONE:
                raise HTTPException(409, t("まだ終わっていません", "Not finished yet"))
            if not setup.finished:
                setup.finish()
        return setup.state()

    # --- 画面 ---------------------------------------------------------------

    if services.static_dir:
        static = services.static_dir
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(static / "setup.html", headers={"Cache-Control": "no-cache"})

    return app


def _explain(error: Exception) -> str:
    if isinstance(error, SetupError | GitHubError):
        return t(
            "GitHub を操作できませんでした。少し待って、もう一度試してください。",
            "Could not use GitHub. Wait a moment and try again.",
        )
    if isinstance(error, SignInError):
        return t(
            "サインインの期限が切れました。もう一度サインインしてください。",
            "The sign-in expired. Sign in again.",
        )
    detail = f"{error.code} {error.message}".strip() if isinstance(error, ArmError) else ""
    return t(
        f"Azure を読めませんでした。少し待って、もう一度試してください。{detail}",
        f"Could not read Azure. Wait a moment and try again. {detail}",
    )
