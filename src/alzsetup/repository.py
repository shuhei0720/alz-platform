"""リポジトリ。GitHub App を作り、入れてもらい、設定をコミットして、パイプラインを見守る。

App は、できあがるポータルが、そのまま使う（alzportal.github）。秘密鍵は、キーコンテナーができるまで
メモリーに置き、できたら取り込む。
"""

from __future__ import annotations

import hashlib
import io
import tarfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from alzkit.config import GitHubRepository
from alzportal import github
from alzportal.github import GitHubApp, GitHubError, SetupError
from alzportal.vault import Key

# 設定のコミットで動く、待つワークフロー（.github/workflows/ の name）。
WORKFLOWS = ("Landing zone", "Portal")
# `main` が保護されているときに、変更を置くブランチ。
BRANCH = "setup/initial"
# PR のマージを待つ回数（10 秒ごと。2 時間）。
MERGE_TRIES = 720


class MemoryKey:
    """GitHub App の秘密鍵を、メモリーにだけ持つ（alzportal.vault.Signer）。"""

    def __init__(self) -> None:
        self._key: RSAPrivateKey | None = None
        self.pem = ""
        self._tags: dict[str, str] = {}

    def read(self) -> Key | None:
        return Key("memory", self._tags) if self._key else None

    def import_pem(self, pem: str, tags: Mapping[str, str]) -> None:
        key = load_pem_private_key(pem.encode(), password=None)
        if not isinstance(key, RSAPrivateKey):
            raise ValueError("RSA の秘密鍵ではありません")
        self._key, self.pem, self._tags = key, pem, dict(tags)

    def sign(self, key: Key, message: bytes) -> bytes:
        assert self._key
        return self._key.sign(message, PKCS1v15(), hashes.SHA256())


@dataclass(frozen=True)
class App:
    """作った GitHub App。"""

    slug: str
    owner: str
    owner_type: str
    install_url: str


@dataclass(frozen=True)
class Commit:
    """`main` の先頭のコミット。"""

    sha: str
    changed: bool
    """いま入れたものか。前と同じ内容なら、何も入れない。"""


@dataclass(frozen=True)
class Workflow:
    """パイプラインの実行。"""

    name: str
    id: int
    url: str
    done: bool
    ok: bool


class Hub:
    def __init__(
        self,
        url: str,
        *,
        api_url: str = github.API_URL,
        web_url: str = github.WEB_URL,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """`url` は、このアプリの URL。GitHub が、作った後と入れた後に、ここへ戻す。"""
        self._url = url.rstrip("/")
        self._api_url = api_url
        self.web_url = web_url.rstrip("/")
        self._transport = transport
        self._clock = clock
        self._sleep = sleep
        self._http = github.client(api_url, transport, timeout=60)
        self.key = MemoryKey()
        self.app: App | None = None
        self.repository: GitHubRepository | None = None
        self._client: GitHubApp | None = None

    # --- App ----------------------------------------------------------------

    def registration(self, state: str, organization: str = "") -> dict[str, Any]:
        """App を作るために、ブラウザーが GitHub へ送るもの。

        `organization` が空なら、個人の App。
        """
        settings = f"organizations/{organization}/settings" if organization else "settings"
        # App の名前は、GitHub 全体で一意。作り直しても重ならないように、末尾を変える。
        suffix = hashlib.sha256(state.encode()).hexdigest()[:8]
        return {
            "action": f"{self.web_url}/{settings}/apps/new?state={state}",
            "manifest": github.manifest(
                f"alz-portal-{suffix}",
                home=f"{self.web_url}/{organization}" if organization else self.web_url,
                callback=f"{self._url}/github/callback",
                installed=f"{self._url}/github/installed",
            ),
        }

    def created(self, code: str) -> None:
        """GitHub から戻ってきた符号を、App の ID と秘密鍵に引き換える。"""
        found = github.convert(self._http, code)
        self.key.import_pem(found["pem"], {"app_id": str(found["id"]), "slug": found["slug"]})
        self.repository = self._client = None
        self.app = App(
            slug=found["slug"],
            owner=found["owner"]["login"],
            owner_type=found["owner"].get("type", "User"),
            install_url=f"{self.web_url}/apps/{found['slug']}/installations/new",
        )

    def repositories(self) -> list[GitHubRepository]:
        """App を入れたリポジトリ。まだ入れていなければ、空。"""
        if self.app is None:
            return []
        found: list[GitHubRepository] = []
        try:
            for installation in self._as_app("GET", "/app/installations"):
                issued = self._as_app(
                    "POST", f"/app/installations/{installation['id']}/access_tokens"
                )
                response = self._http.get(
                    "/installation/repositories",
                    params={"per_page": "100"},
                    headers={"Authorization": f"Bearer {issued['token']}"},
                )
                response.raise_for_status()
                found += [
                    GitHubRepository(
                        owner=item["owner"]["login"],
                        owner_id=item["owner"]["id"],
                        repository=item["name"],
                        repository_id=item["id"],
                        owner_type=item["owner"].get("type", "User"),
                    )
                    for item in response.json()["repositories"]
                ]
        except (httpx.HTTPError, KeyError, ValueError) as error:
            raise SetupError("github") from error
        return found

    def choose(self, repository: GitHubRepository) -> None:
        self.repository = repository
        self._client = GitHubApp(
            repository,
            self.key,
            root_id="",
            portal_url=self._url,
            api_url=self._api_url,
            web_url=self.web_url,
            transport=self._transport,
            clock=self._clock,
        )

    def _as_app(self, method: str, path: str) -> Any:
        key = self.key.read()
        assert key
        token = github.app_token(key, self.key.sign, self._clock())
        response = self._http.request(method, path, headers={"Authorization": f"Bearer {token}"})
        response.raise_for_status()
        return response.json()

    # --- リポジトリ ---------------------------------------------------------

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        assert self._client, "リポジトリを選ぶ前"
        return self._client.request(method, path, **kwargs)

    def head(self) -> str:
        """`main` の先頭のコミット。"""
        return str(self.request("GET", "/git/ref/heads/main")["object"]["sha"])

    def download(self, directory: Path) -> Path:
        """`main` の中身を `directory` に展開し、その最上位を返す。"""
        assert self._client
        archive = self._client.download("/tarball/main")
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(directory, filter="data")
        # GitHub は、`<所有者>-<リポジトリ>-<コミット>/` の下に入れて返す。
        return next(path for path in directory.iterdir() if path.is_dir())

    def commit(
        self,
        files: Mapping[str, str],
        removed: Sequence[str],
        message: str,
        ask: Callable[[str], None],
    ) -> Commit:
        """ファイルを書き換えて `main` に入れ、`main` の先頭のコミットを返す。

        `main` が保護されていれば、変更を置いたブランチから PR を作る画面の URL を `ask` に渡し、
        サインインした人が PR を作って、マージするのを待つ。App は PR を作らない。App の PR が変えて
        よいのは、申請のファイルだけ（.github/workflows/ci.yaml）。
        """
        head = self.head()
        base = self.request("GET", f"/git/commits/{head}")["tree"]["sha"]
        entries: list[dict[str, Any]] = [
            {"path": path, "mode": "100644", "type": "blob", "content": text}
            for path, text in files.items()
        ]
        entries += [
            {"path": path, "mode": "100644", "type": "blob", "sha": None} for path in removed
        ]
        tree = self.request("POST", "/git/trees", json={"base_tree": base, "tree": entries})["sha"]
        if tree == base:
            return Commit(head, changed=False)
        commit = self.request(
            "POST", "/git/commits", json={"message": message, "tree": tree, "parents": [head]}
        )["sha"]
        try:
            self.request("PATCH", "/git/refs/heads/main", json={"sha": commit})
            return Commit(str(commit), changed=True)
        except GitHubError as error:
            # 保護されたブランチへの直接の書き込みは、断られる。
            if error.status not in (403, 409, 422):
                raise
        # 中身が同じなら、やり直しても、同じブランチになる。
        return self._merged(f"{BRANCH}-{tree[:7]}", str(commit), ask)

    def _merged(self, branch: str, commit: str, ask: Callable[[str], None]) -> Commit:
        assert self.repository
        owner, name = self.repository.owner, self.repository.repository
        try:
            self.request("POST", "/git/refs", json={"ref": f"refs/heads/{branch}", "sha": commit})
        except GitHubError as error:
            # 前に置いたもの。
            if error.status != 422:
                raise
        ask(f"{self.web_url}/{owner}/{name}/compare/main...{branch}?expand=1")
        for _ in range(MERGE_TRIES):
            for pull in self.request(
                "GET", "/pulls", params={"head": f"{owner}:{branch}", "state": "all"}
            ):
                if pull["merged_at"]:
                    return Commit(str(pull["merge_commit_sha"]), changed=True)
            self._sleep(10)
        raise GitHubError(0, "プル リクエストが、マージされない")

    # --- パイプライン -------------------------------------------------------

    def workflows(self, commit: str) -> list[Workflow]:
        """このコミットで動いた、待つワークフロー。"""
        runs = self.request("GET", "/actions/runs", params={"head_sha": commit})["workflow_runs"]
        newest: dict[str, dict[str, Any]] = {}
        for run in runs:
            if run["name"] in WORKFLOWS and run["event"] == "push":
                known = newest.get(run["name"])
                if known is None or run["id"] > known["id"]:
                    newest[run["name"]] = run
        return [
            Workflow(
                name=name,
                id=newest[name]["id"],
                url=newest[name]["html_url"],
                done=newest[name]["status"] == "completed",
                ok=newest[name]["conclusion"] == "success",
            )
            for name in WORKFLOWS
            if name in newest
        ]

    def rerun(self, run_id: int) -> None:
        """失敗したジョブから、やり直す。"""
        self.request("POST", f"/actions/runs/{run_id}/rerun-failed-jobs")
