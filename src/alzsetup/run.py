"""実行。画面の「実行」で始め、ポータルが動くまでを、順に進める（`Runner`）。

やめるときの、全部の片付けも、同じ仕組みで進める（`Removal`）。
どの段も、何度実行しても結果は同じ。失敗したら、画面の「やり直す」で、その段から続ける。
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from alzkit import config, naming, roles, seed, unseed
from alzkit.arm import ArmError, ArmOperationFailed, ArmWriter, TokenCredential
from alzkit.config import Platform
from alzkit.graph import GraphClient, GraphError
from alzkit.paths import RepoPaths
from alzkit.seed import Change
from alzportal.github import GitHubError
from alzportal.i18n import t
from alzportal.vault import SigningKey, VaultError
from alzsetup import settings
from alzsetup.azure import (
    AUTHORIZATION_API,
    NotAllowed,
    RootAccess,
    prepare_management_groups,
    when_allowed,
)
from alzsetup.repository import Commit, Hub, Workflow
from alzsetup.settings import Answers, Edited
from alzsetup.signin import SignInError

log = logging.getLogger("alzsetup")

WAITING, RUNNING, DONE, FAILED = "waiting", "running", "done", "failed"
# 強い権限は、access から restore の間だけ持つ。途中で止まったときも外す。
STEPS = ("access", "seed", "key", "restore", "commit", "pipelines", "portal")
REMOVAL_STEPS = ("access", "remove", "restore")
COMMIT_MESSAGE = "chore: 初期設定の結果を書く\n\n初期設定の画面で決めた設定と、種まきの結果。"
# ロールが効くのを待つ回数と間隔（秒）。
ROLE_TRIES = 60
WAIT_SECONDS = 10
# パイプラインが始まるのを待つ回数（1 回 WAIT_SECONDS 秒）。
START_TRIES = 30


class Stopped(Exception):
    """この段を続けられない。文言は、画面にそのまま出す。日本語と英語。"""

    def __init__(self, ja: str, en: str) -> None:
        super().__init__(ja)
        self.ja, self.en = ja, en


@dataclass
class Step:
    name: str
    state: str = WAITING
    count: int = 0
    """この段で終えた件数（種まきと、片付けだけ）。"""
    latest: str = ""
    """いましていること（種まきと、片付けだけ。日本語）。"""
    ask: str = ""
    """サインインした人に、開いてもらう URL（`main` が保護されているときの PR だけ）。"""
    error: tuple[str, str] | None = None

    def report(self, change: Change) -> None:
        self.count += 1
        self.latest = change.title


@dataclass
class Progress:
    steps: list[Step]
    workflows: list[Workflow] = field(default_factory=list)
    portal_url: str = ""
    held: bool = False
    """止まったときに、作業の間の権限を外せず、残っている。"""

    @property
    def state(self) -> str:
        states = {step.state for step in self.steps}
        for state in (FAILED, RUNNING):
            if state in states:
                return state
        return DONE if states == {DONE} else WAITING if states == {WAITING} else RUNNING


class Work:
    """段を順に進める。止まったら、止まった段から続けられる。"""

    def __init__(self, access: RootAccess, actions: Mapping[str, Callable[[Step], None]]) -> None:
        self._access = access
        self._actions = {
            "access": lambda _: access.ensure(),
            "restore": lambda _: access.restore(),
            **actions,
        }
        self._thread: threading.Thread | None = None
        self.progress = Progress([])

    def start(self) -> None:
        """終わっていない段から、裏で進める。動いている間は、何もしない。"""
        if self._thread and self._thread.is_alive():
            return
        for step in self.progress.steps:
            if step.state == FAILED:
                step.state, step.error = WAITING, None
        self.progress.held = False
        self._thread = threading.Thread(target=self.work, daemon=True)
        self._thread.start()

    def work(self) -> None:
        for step in self.progress.steps:
            if step.state == DONE:
                continue
            step.state, step.count, step.latest, step.ask = RUNNING, 0, "", ""
            try:
                self._actions[step.name](step)
            except Exception as error:
                log.exception("%s が止まった", step.name)
                self._release()
                step.error = _explain(error)
                step.state = FAILED
                return
            step.state, step.latest, step.ask = DONE, "", ""

    def _release(self) -> None:
        """途中で止まったとき、強い権限を持ったままにしない。やり直すときに、また付ける。"""
        steps = {step.name: step for step in self.progress.steps}
        if steps["restore"].state == DONE:
            return
        try:
            self._access.restore()
        except Exception:
            log.exception("作業の間の権限を外せない")
        self.progress.held = self._access.held
        if steps["access"].state == DONE:
            steps["access"].state = WAITING


class Runner(Work):
    def __init__(
        self,
        *,
        hub: Hub,
        source: RepoPaths,
        directory: Path,
        edited: Edited,
        answers: Answers,
        access: RootAccess,
        connect: Callable[[], ArmWriter],
        graph: GraphClient,
        own_credential: TokenCredential,
        own_principal_id: str,
        vault_transport: httpx.BaseTransport | None = None,
        portal_transport: httpx.BaseTransport | None = None,
        seeding: Callable[..., seed.Result] = seed.run,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """`source` はリポジトリの `main` の中身、`directory` は変更を当てた設定を作る場所。

        `own_credential` と `own_principal_id` は、このアプリのマネージド ID。鍵の取り込みに使う。
        """
        super().__init__(
            access,
            {
                "seed": self._seed,
                "key": self._import_key,
                "commit": self._commit_settings,
                "pipelines": self._watch,
                "portal": self._open_portal,
            },
        )
        self.progress = Progress([Step(name) for name in STEPS])
        self._hub = hub
        self._answers = answers
        self._connect = connect
        self._graph = graph
        self._own_credential = own_credential
        self._own_principal_id = own_principal_id
        self._vault_transport = vault_transport
        self._portal = httpx.Client(transport=portal_transport, timeout=60)
        self._seeding = seeding
        self._sleep = sleep
        self._paths, self._edited = settings.write(source, edited, directory)
        self._platform: Platform = config.load(self._paths.config)
        self._commit = Commit("", changed=False)

    # --- 段 -----------------------------------------------------------------

    def _seed(self, step: Step) -> None:
        arm = self._connect()
        prepare_management_groups(arm, self._platform.tenant_id, sleep=self._sleep)
        result = when_allowed(
            lambda: self._seeding(
                self._platform,
                arm,
                self._graph,
                apply=True,
                billing_scope=self._answers.billing_scope or None,
                report=step.report,
                sleep=self._sleep,
            ),
            sleep=self._sleep,
            tries=6,
        )
        seed.write_seed_file(self._paths.config, self._platform, result)
        self._edited.files[settings.SEED] = (self._paths.root / settings.SEED).read_text(
            encoding="utf-8"
        )
        self.progress.portal_url = f"https://{result.portal_hostname}"

    def _import_key(self, _: Step) -> None:
        """GitHub App の鍵を、キーコンテナーに取り込む。取り込む間だけ、自分に権限を付ける。"""
        app = self._hub.key.read()
        assert app
        portal = naming.portal(self._platform)
        vault = SigningKey(portal.vault_uri, self._own_credential, transport=self._vault_transport)
        arm = self._connect()
        role = portal.signing_role_id
        path = roles.assignment_id(portal.vault_id, role.rsplit("/", 1)[-1], self._own_principal_id)
        body = {
            "properties": {
                "roleDefinitionId": role,
                "principalId": self._own_principal_id,
                "principalType": "ServicePrincipal",
            }
        }
        try:
            arm.put(path, AUTHORIZATION_API, body)
            for attempt in range(ROLE_TRIES):
                try:
                    vault.import_pem(self._hub.key.pem, app.tags)
                    break
                except (VaultError, httpx.HTTPError):
                    # 権限が効くまでと、作ったばかりのキーコンテナーの名前が引けるまで。
                    if attempt == ROLE_TRIES - 1:
                        raise
                    self._sleep(WAIT_SECONDS)
        finally:
            arm.delete(path, AUTHORIZATION_API, missing_ok=True)

    def _commit_settings(self, step: Step) -> None:
        """設定と種まきの結果を `main` に入れる。これで、パイプラインが動く。"""

        def ask(url: str) -> None:
            step.ask = url

        self._commit = self._hub.commit(
            self._edited.files, self._edited.removed, COMMIT_MESSAGE, ask
        )

    def _watch(self, _: Step) -> None:
        """設定のコミットで動いたパイプラインが、全部終わるまで待つ。

        前と同じ設定なら、新しくは動かない。前に動いたものがあれば、その結果だけを確かめる。
        """
        expected = 2 if self._commit.changed else 0
        for run in self.progress.workflows:
            # やり直し。失敗したジョブから、もう一度。
            if run.done and not run.ok:
                self._hub.rerun(run.id)
        waited = 0
        while True:
            self._sleep(WAIT_SECONDS)
            waited += 1
            try:
                self.progress.workflows = self._hub.workflows(self._commit.sha)
            except GitHubError as error:
                # 一時的につながらないだけなら、次に読む。
                if error.status in (401, 403, 404):
                    raise
                continue
            runs = self.progress.workflows
            if len(runs) < expected:
                if waited > START_TRIES:
                    raise Stopped(
                        "パイプラインが始まりません。"
                        "リポジトリの Actions が有効か、確かめてください。",
                        "The pipelines do not start. Check that Actions is enabled "
                        "in the repository.",
                    )
                continue
            if all(run.done for run in runs):
                break
        if failed := [run.name for run in runs if not run.ok]:
            names = "、".join(failed)
            raise Stopped(
                f"パイプラインが失敗しました（{names}）。リンクから理由を確かめてください。"
                "一時的な失敗なら、「やり直す」で、失敗したところから続けられます。",
                f"The pipeline failed ({', '.join(failed)}). Open the link to see why. If the "
                "failure was temporary, choose Retry to continue from the failed part.",
            )

    def _open_portal(self, _: Step) -> None:
        """ポータルが応えるまで待つ。サインインの画面へ案内されれば、動いている。"""
        for attempt in range(START_TRIES):
            try:
                if self._portal.get(self.progress.portal_url).status_code < 500:
                    return
            except httpx.HTTPError:
                if attempt == START_TRIES - 1:
                    raise
            self._sleep(WAIT_SECONDS)
        raise Stopped("ポータルが応えません。", "The portal does not respond.")


class Removal(Work):
    """常設部分とポータルを、全部消す（alzkit.unseed）。GitHub には、何もしない。"""

    def __init__(
        self,
        platform: Platform,
        *,
        access: RootAccess,
        connect: Callable[[], ArmWriter],
        graph: GraphClient,
        removing: Callable[..., seed.Result] = unseed.run,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(access, {"remove": self._remove})
        self.progress = Progress([Step(name) for name in REMOVAL_STEPS])
        self.platform = platform
        self._connect = connect
        self._graph = graph
        self._removing = removing
        self._sleep = sleep

    def _remove(self, step: Step) -> None:
        self._removing(
            self.platform,
            self._connect(),
            self._graph,
            apply=True,
            report=step.report,
            sleep=self._sleep,
        )


def _explain(error: Exception) -> tuple[str, str]:
    """画面に出す、止まった理由。"""
    if isinstance(error, Stopped):
        return error.ja, error.en
    if isinstance(error, unseed.StillDeployed):
        return (
            "基盤がまだ残っています。ポータルの「管理」にある「基盤のデプロイ」で、"
            "「ふだんは残すものも消す」を選んで基盤を削除してから、もう一度始めてください。",
            "The platform is still deployed. In the portal, open Admin, then Platform deployment, "
            "and destroy the platform with “Also delete what normally stays” selected. "
            "Then start again.",
        )
    if isinstance(error, NotAllowed):
        return (
            "グローバル管理者のロールがないので、進められません。グローバル管理者でサインインして、"
            "はじめからやり直してください。",
            "The Global Administrator role is needed. Sign in as a Global Administrator "
            "and start over.",
        )
    if isinstance(error, SignInError):
        return (
            "サインインの期限が切れました。もう一度サインインしてから、「やり直す」を押してください。",
            "The sign-in expired. Sign in again, then choose Retry.",
        )
    if isinstance(error, seed.BillingRoleRefused):
        return (
            "選んだ請求先で、ロールを割り当てる権限がありません（請求先の所有者が要ります）。"
            "「設定を選び直す」で、別の請求先か、「使わない」を選んでください。",
            "You cannot assign roles in the billing scope you chose (its owner can). "
            "Choose “Change the settings”, then another billing scope or “Do not use this”.",
        )
    if isinstance(error, ArmError | ArmOperationFailed):
        reason = f"Azure: {error.code} {error.message}".strip()
        return (reason, reason)
    if isinstance(error, GraphError):
        reason = f"Entra ID: {error.code} {error.message}".strip()
        return (reason, reason)
    if isinstance(error, GitHubError):
        return f"GitHub: {error}", f"GitHub: {error}"
    # 中身は、記録（コンテナーのログ）にだけ書く。
    return (
        f"思いがけないエラーです（{type(error).__name__}）。",
        f"Unexpected error ({type(error).__name__}).",
    )


def describe(progress: Progress) -> dict[str, Any]:
    """画面に返す形。"""
    return {
        "state": progress.state,
        "steps": [
            {
                "name": step.name,
                "state": step.state,
                "count": step.count,
                "latest": step.latest,
                "ask": step.ask,
                "error": t(*step.error) if step.error else "",
            }
            for step in progress.steps
        ],
        "workflows": [
            {"name": run.name, "url": run.url, "done": run.done, "ok": run.ok}
            for run in progress.workflows
        ],
        "portal_url": progress.portal_url,
        "held": progress.held,
    }
