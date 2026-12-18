"""基盤のパイプラインの起動と、進み具合。"""

from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx
import pytest
import yaml

from alzkit import config
from alzkit.paths import RepoPaths
from alzportal import demo, pipeline
from alzportal.github import INSTALLED, AppStatus, GitHubApp
from alzportal.pipeline import (
    CANCELLED,
    CHANGE,
    DAILY,
    DEPLOY,
    DESTROY,
    FAILED,
    MANUAL,
    QUEUED,
    RUNNING,
    SKIPPED,
    SUCCEEDED,
    Busy,
    Pipeline,
    Run,
)
from alzportal.records import Records, RecordsError

pytestmark = pytest.mark.req("FR-PRT-12")

TANAKA = demo.BY_KEY["tanaka"].principal


@pytest.fixture(autouse=True)
def ready(hub: demo.DemoGitHub, vault: demo.DemoVault) -> None:
    """初期設定が済んでいる（App があり、インストールしてあり、鍵がある）。"""
    hub.exists = hub.installed = True
    tags = {"app_id": str(hub.APP_ID), "slug": hub.SLUG}
    vault.key = {"key": demo.jwk(hub.key), "tags": tags}


@pytest.fixture
def later(hub: demo.DemoGitHub) -> Any:
    """見本のパイプラインの時計を、ジョブ何個分か進める。"""
    now = [time.time()]
    hub.clock = lambda: now[0]

    def advance(jobs: float) -> None:
        now[0] += jobs * demo.PACE

    return advance


def _names(repo: RepoPaths, layer: str | None = None) -> list[str]:
    stacks = [stack for stack in config.load_stacks(repo.config) if stack.layer != "portal"]
    return [stack.name for stack in stacks if layer is None or stack.layer == layer]


def test_history_tells_what_ran_and_who_started_it(pipeline: Pipeline) -> None:
    daily, change, deploy = pipeline.runs()

    assert (daily.action, change.action, deploy.action) == (DAILY, CHANGE, DEPLOY)
    assert {run.state for run in (daily, change, deploy)} == {SUCCEEDED}
    # ポータルから起動したものだけ、だれが起動したかが分かる。
    assert (daily.by, change.by, deploy.by) == ("", "", "田中 恵")
    assert pipeline.current() is None
    assert pipeline.shown() == deploy


@pytest.mark.req("FR-PRT-08", "FR-PRT-13")
def test_start_records_the_person_and_sends_github_only_a_number(
    pipeline: Pipeline, hub: demo.DemoGitHub, table: demo.DemoTable
) -> None:
    sent: list[httpx.Request] = []
    answer = hub.transport().handler

    def watch(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return answer(request)

    pipeline._github._http._transport = httpx.MockTransport(watch)

    run = pipeline.start(TANAKA, DEPLOY)

    dispatch = next(request for request in sent if request.url.path.endswith("/dispatches"))
    body = json.loads(dispatch.content)
    assert body["ref"] == "main"
    assert body["inputs"]["action"] == "deploy"
    assert re.fullmatch(r"[0-9a-f]{8}", body["inputs"]["request"])
    # GitHub には、人の名前も ID も送らない。
    assert all(TANAKA.name not in request.content.decode() for request in sent)
    assert all(TANAKA.object_id not in request.content.decode() for request in sent)
    # だれが起動したかは、ポータルの記録にある。
    written = table.rows[-1]
    assert (written["Who"], written["What"]) == ("田中 恵", "deploy")
    assert written["Target"] == body["inputs"]["request"] == run.operation
    assert pipeline.runs()[0].by == "田中 恵"


def test_progress_follows_the_stacks_in_order(
    pipeline: Pipeline, repo: RepoPaths, later: Any
) -> None:
    names = _names(repo)
    run = pipeline.start(TANAKA, DEPLOY)
    assert pipeline.current() is not None

    # はじめのジョブ（何をするかを決める）が終わり、1 つ目のスタックの plan が動いている。
    later(1.5)
    first, *rest = pipeline.steps(pipeline.shown() or run)
    assert (first.name, first.state, first.phase) == (names[0], RUNNING, "plan")
    assert [step.name for step in rest] == names[1:]
    assert {step.state for step in rest} == {QUEUED}

    # 1 つ目が終わり、2 つ目の apply が動いている。
    later(4)
    first, second, *rest = pipeline.steps(pipeline.shown() or run)
    assert (first.state, second.state, second.phase) == (SUCCEEDED, RUNNING, "apply")
    assert {step.state for step in rest} == {QUEUED}

    later(3 * len(names))
    shown = pipeline.shown()
    assert shown and shown.state == SUCCEEDED and shown.action == DEPLOY
    assert {step.state for step in pipeline.steps(shown)} == {SUCCEEDED}
    assert pipeline.current() is None


def test_destroy_goes_bottom_up_and_ends_with_the_check(
    pipeline: Pipeline, repo: RepoPaths, later: Any
) -> None:
    removable = _names(repo, "landing-zone")
    pipeline.start(TANAKA, DESTROY, "alz")

    later(1.5)
    running = pipeline.shown()
    assert running and running.action == DESTROY
    steps = pipeline.steps(running)
    # 常設部分は削除しない。最後に、残っているものがないことを確かめる。
    assert [step.name for step in steps] == [*reversed(removable), "verify"]
    assert (steps[0].state, steps[0].phase) == (RUNNING, "plan")

    later(2 * len(removable) + 2)
    finished = pipeline.shown()
    assert finished and finished.state == SUCCEEDED
    assert {step.state for step in pipeline.steps(finished)} == {SUCCEEDED}


def test_second_operation_waits_for_the_first(pipeline: Pipeline, later: Any) -> None:
    pipeline.start(TANAKA, DEPLOY)

    with pytest.raises(Busy):
        pipeline.start(TANAKA, DESTROY, "alz")
    later(1)
    with pytest.raises(Busy):
        pipeline.start(TANAKA, DEPLOY)


def test_destroy_waits_for_a_vending_run(
    pipeline: Pipeline, hub: demo.DemoGitHub, table: demo.DemoTable
) -> None:
    """払い出しの適用と、基盤の削除が重なると、消したものが作り直されて残る。"""
    hub.vending = True
    before = len(table.rows)

    with pytest.raises(Busy, match="払い出し"):
        pipeline.start(TANAKA, DESTROY, "alz")

    # 何も起動していないし、記録も残していない。デプロイは、重なってもよい。
    assert len(table.rows) == before
    assert pipeline.current() is None
    assert pipeline.start(TANAKA, DEPLOY).action == DEPLOY


def test_run_counts_as_running_before_github_lists_it(
    github: GitHubApp, records: Records, repo: RepoPaths, hub: demo.DemoGitHub
) -> None:
    """起動した直後は、GitHub の一覧に、まだ出てこないことがある。その間も、次を起動させない。"""
    pipeline = Pipeline(github, records, config.load_stacks(repo.config), remember=0)
    run = pipeline.start(TANAKA, DEPLOY)
    del hub.runs[0]

    current = pipeline.current()

    assert current and current.operation == run.operation and current.state == QUEUED
    assert {step.state for step in pipeline.steps(current)} == {QUEUED}
    with pytest.raises(Busy):
        pipeline.start(TANAKA, DEPLOY)


@pytest.mark.req("FR-PRT-08")
def test_nothing_starts_when_the_record_cannot_be_written(
    github: GitHubApp, repo: RepoPaths, hub: demo.DemoGitHub
) -> None:
    refuse = httpx.MockTransport(lambda request: httpx.Response(403))
    records = Records("https://t.example", "records", demo.DemoCredential(), transport=refuse)
    pipeline = Pipeline(github, records, config.load_stacks(repo.config), remember=0)
    before = len(hub.runs)

    with pytest.raises(RecordsError):
        pipeline.start(TANAKA, DEPLOY)

    assert len(hub.runs) == before


def test_number_on_a_run_started_elsewhere_is_not_trusted(
    pipeline: Pipeline, hub: demo.DemoGitHub
) -> None:
    """GitHub の画面から、ポータルの番号をまねて起動しても、ポータルの記録とは結び付けない。"""
    forged = {
        "id": 2000,
        "event": "workflow_dispatch",
        "title": f"destroy {hub.FIRST_DEPLOY}",
        "at": time.time() - 3600,
        "reported": True,
        "actor": "someone",
    }
    hub.runs.insert(0, forged)

    run = pipeline.runs()[0]

    assert (run.action, run.by, run.operation) == (DESTROY, "", "")


def test_history_survives_unreadable_records(
    github: GitHubApp, repo: RepoPaths, hub: demo.DemoGitHub
) -> None:
    refuse = httpx.MockTransport(lambda request: httpx.Response(503))
    records = Records("https://t.example", "records", demo.DemoCredential(), transport=refuse)
    pipeline = Pipeline(github, records, config.load_stacks(repo.config), remember=0)

    runs = pipeline.runs()

    assert [run.action for run in runs] == [DAILY, CHANGE, DEPLOY]
    assert {run.by for run in runs} == {""}


def test_finishing_tells_the_portal_to_read_the_platform_again(
    github: GitHubApp, records: Records, repo: RepoPaths, later: Any
) -> None:
    told: list[bool] = []
    stacks = config.load_stacks(repo.config)
    pipeline = Pipeline(github, records, stacks, on_finish=lambda: told.append(True), remember=0)

    pipeline.start(TANAKA, DEPLOY)
    pipeline.runs()
    assert told == []

    later(100)
    pipeline.runs()
    pipeline.runs()

    assert told == [True]


# --- GitHub の実際の答えの形 ------------------------------------------------


class Canned:
    """決まった答えを返す GitHub。実環境で見た、ジョブの並びを確かめるのに使う。"""

    def __init__(self, run: dict[str, Any], jobs: list[tuple[str, str, str | None]]) -> None:
        self._run = run
        self._jobs = [
            {"name": name, "status": status, "conclusion": conclusion, "html_url": f"log/{name}"}
            for name, status, conclusion in jobs
        ]

    def status(self) -> AppStatus:
        return AppStatus(INSTALLED, "portal")

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        return {"workflow_runs": [self._run]} if path.endswith("/runs") else {"jobs": self._jobs}


def _steps(
    repo: RepoPaths,
    records: Records,
    title: str,
    status: str,
    conclusion: str | None,
    jobs: list[tuple[str, str, str | None]],
) -> tuple[Run, dict[str, pipeline.Step]]:
    run = {
        "id": 7,
        "event": "workflow_dispatch",
        "display_title": title,
        "status": status,
        "conclusion": conclusion,
        "created_at": "2026-12-18T06:36:34Z",
        "html_url": "run/7",
        "triggering_actor": {"login": "portal[bot]"},
    }
    canned: Any = Canned(run, jobs)
    made = Pipeline(canned, records, config.load_stacks(repo.config), remember=0)
    shown = made.shown()
    assert shown
    return shown, {step.name: step for step in made.steps(shown)}


DONE, OK, SKIP = "completed", "success", "skipped"


def test_failed_destroy_shows_where_it_stopped(repo: RepoPaths, records: Records) -> None:
    """削除は終わったが、最後の確認が失敗した実行（実環境で見た並び）。"""
    jobs: list[tuple[str, str, str | None]] = [
        ("Settings", DONE, OK),
        ("destroy landing-zones (sales-portal) / Plan", DONE, OK),
        # 削除の実行にも、デプロイのジョブが「飛ばした」として並ぶ。
        ("management-groups", DONE, SKIP),
        ("policy", DONE, SKIP),
        ("landing-zones (${{ matrix.name }})", DONE, SKIP),
        ("Report", DONE, SKIP),
        ("destroy landing-zones (sales-portal) / Apply", DONE, OK),
        ("destroy landing-zones (sales-portal) / Live spec", DONE, SKIP),
        ("destroy policy / Plan", DONE, OK),
        ("destroy policy / Apply", DONE, OK),
        ("destroy policy / Live spec", DONE, SKIP),
        ("Verify nothing is left", DONE, "failure"),
    ]

    run, steps = _steps(repo, records, "destroy 0a1b2c3d", DONE, "failure", jobs)

    assert (run.action, run.state) == (DESTROY, FAILED)
    assert steps["landing-zones"].state == SUCCEEDED
    assert steps["policy"].state == SUCCEEDED
    assert (steps["verify"].state, steps["verify"].url) == (FAILED, "log/Verify nothing is left")
    # 実行が終わっているのに、ジョブのないスタックは、実行されなかった。
    assert steps["connectivity"].state == SKIPPED
    assert "bootstrap" not in steps


def test_step_between_two_jobs_is_still_running(repo: RepoPaths, records: Records) -> None:
    """plan が終わって、apply がまだ一覧に出ていない間も、そのスタックは途中。"""
    jobs: list[tuple[str, str, str | None]] = [
        ("Settings", DONE, OK),
        ("bootstrap / Plan", DONE, OK),
        ("bootstrap / Apply", DONE, SKIP),
        ("bootstrap / Live spec", DONE, OK),
        ("management-groups-canary / Plan", DONE, OK),
        ("policy-canary", "queued", None),
    ]

    _, steps = _steps(repo, records, "deploy", "in_progress", None, jobs)

    assert steps["bootstrap"].state == SUCCEEDED
    assert steps["management-groups-canary"].state == RUNNING
    assert steps["policy-canary"].state == RUNNING
    assert steps["management-groups"].state == QUEUED


def test_cancelled_and_failed_steps_point_at_their_logs(repo: RepoPaths, records: Records) -> None:
    jobs: list[tuple[str, str, str | None]] = [
        ("bootstrap / Plan", DONE, OK),
        ("bootstrap / Apply", DONE, "failure"),
        ("bootstrap / Live spec", DONE, SKIP),
        ("management-groups-canary / Plan", DONE, "cancelled"),
        ("policy-canary", DONE, SKIP),
    ]

    run, steps = _steps(repo, records, "deploy", DONE, "failure", jobs)

    assert run.state == FAILED
    assert (steps["bootstrap"].state, steps["bootstrap"].url) == (FAILED, "log/bootstrap / Apply")
    assert steps["management-groups-canary"].state == CANCELLED
    assert steps["policy-canary"].state == SKIPPED


def test_manual_run_without_a_known_title_is_just_manual(repo: RepoPaths, records: Records) -> None:
    """題を付ける前の実行や、題を読めない実行。デプロイか削除かを、決めつけない。"""
    run = {
        "id": 7,
        "event": "workflow_dispatch",
        "display_title": "Landing zone",
        "status": DONE,
        "conclusion": OK,
        "created_at": "2026-12-18T06:36:34Z",
        "html_url": "run/7",
        "triggering_actor": {"login": "someone"},
    }
    canned: Any = Canned(run, [])
    made = Pipeline(canned, records, config.load_stacks(repo.config), remember=0)

    assert [found.action for found in made.runs()] == [MANUAL]
    assert made.shown() is None


@pytest.mark.req("FR-CICD-06")
def test_workflow_titles_its_runs_the_way_the_portal_reads_them(repo: RepoPaths) -> None:
    """ワークフローの実行の題（run-name）と入力が、ポータルの読み方と合っていること。"""
    path = repo.root / ".github" / "workflows" / pipeline.WORKFLOW
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    # YAML は、キーの on を真偽値の True として読む。
    inputs = workflow[True]["workflow_dispatch"]["inputs"]

    assert {"action", "confirm", "request"} <= set(inputs)
    assert {DEPLOY, DESTROY} <= set(inputs["action"]["options"])
    expected = "${{ inputs.action }}${{ inputs.request && format(' {0}', inputs.request) || '' }}"
    assert workflow["run-name"] == expected
    for title in ("deploy 0a1b2c3d", "destroy 0a1b2c3d", "plan"):
        assert pipeline._TITLE.fullmatch(title)
