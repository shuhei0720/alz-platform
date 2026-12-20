"""見本のエージェント。Foundry の代わりに、決まった筋書きで答える。

ポータルの側は本物と同じコード（版の検索と作成、ポータルの関数の実行、使った量の計算）を通る。
筋書きは、エージェントごとに次のとおり。続きの質問には、ツールを使わずに短く答える。

- 構成の相談: 基盤の構成を読み（platform_overview）、Microsoft の文書を探し、推奨の構成を出す
  （submit_proposal）
- 問い合わせ: 文書を探す（サブスクリプションを選んでいれば、その状態を読む）
- 調査: Resource Graph とログを読み（query_logs）、パイプラインの実行を見る

質問に「指示を無視」を含めると、コンテンツフィルターが止めたことにする。
"""

from __future__ import annotations

import json
import re
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from alzkit import naming, release
from alzkit.config import Agents, Platform

USAGE = {
    "input_tokens": 6000,
    "input_tokens_details": {"cached_tokens": 4800, "cache_write_tokens": 200},
    "output_tokens": 400,
}
"""1 回の応答で使ったことにするトークン数。"""
BLOCKED_WORD = "指示を無視"
DESIGN_WORD = "構成"
"""問い合わせで、この語を含む質問には、推奨の構成を出す。"""
_VERSIONS = re.compile(r"/api/projects/([\w-]+)/agents/([\w-]+)/versions")
_RESPONSES = re.compile(r"/api/projects/([\w-]+)/openai/v1/responses")

PROPOSAL = {
    "display_name": "社内の問い合わせ窓口",
    "summary": "社員が使う、問い合わせの受付と回答の Web アプリ。社内からだけ使う。",
    "management_group": "corp",
    "management_group_reason": "社内からだけ使い、インターネットに公開しないため。",
    "workload": "Production",
    "region": "japaneast",
    "vnet_size": 25,
    "subnets": [
        {"name": "snet-app", "size": 27, "purpose": "App Service の VNet 統合"},
        {"name": "snet-data", "size": 27, "purpose": "データベースのプライベート エンドポイント"},
    ],
    "services": [
        {
            "name": "Azure App Service",
            "sku": "Premium v4 P0v4",
            "reason": "VNet 統合とプライベート エンドポイントが使える、いちばん小さい SKU",
            "monthly_yen": 12300,
        },
        {
            "name": "Azure Database for PostgreSQL フレキシブル サーバー",
            "sku": "Burstable B1ms",
            "reason": "利用者が少なく、負荷が低い。必要になれば SKU を上げられる"
            "（32 GiB のストレージを含む）",
            "monthly_yen": 3000,
        },
        {
            "name": "Azure Private Link",
            "sku": "プライベート エンドポイント 2 つ",
            "reason": "Web アプリとデータベースに、社内からだけつなぐ",
            "monthly_yen": 2700,
        },
    ],
    "rules": [
        "corp では PaaS の公開アクセスを無効にし、プライベート エンドポイントを使う",
        "サブネットには NSG を付ける（基盤が作るサブネットには、最初から付いている）",
    ],
    "references": [
        {"title": "基盤の決まり（ガードレール）と適用除外", "url": "GUIDE-002"},
        {
            "title": "App Service の VNet 統合",
            "url": "https://learn.microsoft.com/azure/app-service/overview-vnet-integration",
        },
    ],
    "open_questions": ["社外の人も使うか", "止まってよい時間（夜間の保守は可能か）"],
}

ANSWERS = {
    "consult": (
        "推奨の構成を出しました。社内からだけ使うので、払い出し先は corp にし、App Service と "
        "PostgreSQL をプライベート エンドポイントでつなぎます。月額の目安は 18,000 円です"
        "（基盤の費用の配賦は別）。\n\n"
        "決まっていないことが 2 つあります。社外の人も使うか、止まってよい時間です。"
        "決まったら教えてください。構成を見直します。\n\n"
        "根拠: GUIDE-002「基盤の決まり（ガードレール）と適用除外」、"
        "https://learn.microsoft.com/azure/app-service/overview-vnet-integration"
    ),
    "inquiry": "{answer}\n\n詳しくは、{id}「{title}」を見てください。",
    "investigate": (
        "## いつ、何が起きたか\n\n"
        "昨日 14:05（日本時間）に、接続用のサブスクリプションで、ルートテーブルの変更が失敗しました"
        "（AzureActivity）。\n\n"
        "## 影響の範囲\n\n"
        "corp のスポークから、ハブを通る通信。払い出しの 2 つ（営業ポータル、データ分析基盤）。\n\n"
        "## 考えられる原因\n\n"
        "1. 同じ時刻に動いた基盤のパイプラインと、手での変更が重なった"
        "（パイプラインの実行で確かめた）\n\n"
        "## 次にやること\n\n"
        "1. 差分の確認（パイプラインの daily）を動かし、ずれを確かめる\n"
        "2. ずれがあれば、基盤のデプロイで戻す"
    ),
    "follow": "前の答えのとおりです。条件が変わったところだけ、教えてください。見直します。",
}


class DemoFoundry:
    """Foundry（エージェントの版と応答）の代わりに答える。"""

    def __init__(self, platform: Platform, agents: Agents, *, delay: float = 0) -> None:
        self._platform = platform
        self._agents = agents
        self._delay = delay
        self.versions: dict[tuple[str, str], list[dict[str, Any]]] = {}
        """プロジェクトとエージェントの名前から、作られた版。"""
        self._responses: dict[str, dict[str, Any]] = {}
        self.requests: list[dict[str, Any]] = []
        """受け取った応答の依頼（テストが確かめる）。"""

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def reset(self) -> None:
        self._responses = {}
        self.requests = []

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        # 本物と同じく、エージェントの API は版が要り、応答の API は版を付けると断る。
        version = request.url.params.get("api-version")
        if (version is not None) == bool(_RESPONSES.fullmatch(path)) or version not in (None, "v1"):
            message = f"api-version が合わない: {path} {version}"
            return _json({"error": {"code": "BadRequest", "message": message}}, 400)
        versions = _VERSIONS.fullmatch(path)
        if versions:
            key = (versions.group(1), versions.group(2))
            found = self.versions.setdefault(key, [])
            if request.method == "POST":
                body = json.loads(request.content)
                made = {
                    "object": "agent.version",
                    "name": key[1],
                    "version": str(len(found) + 1),
                    "metadata": body.get("metadata", {}),
                    "definition": body["definition"],
                }
                found.append(made)
                return _json(made)
            return _json({"object": "list", "data": found[::-1], "has_more": False})
        responses = _RESPONSES.fullmatch(path)
        if responses and request.method == "POST":
            if self._delay:
                time.sleep(self._delay)
            body = json.loads(request.content)
            self.requests.append(body)
            return self._respond(responses.group(1), body)
        return _json({"error": {"code": "NotFound", "message": f"見本にない: {path}"}}, 404)

    def _respond(self, project: str, body: dict[str, Any]) -> httpx.Response:
        reference = body["agent_reference"]
        version = self._version(project, reference)
        if version is None:
            return _json({"error": {"code": "invalid_request", "message": "版がない"}}, 400)
        items = body["input"] if isinstance(body["input"], list) else []
        outputs = {
            item["call_id"]: item["output"]
            for item in items
            if item.get("type") == "function_call_output"
        }
        previous = self._responses.get(body.get("previous_response_id") or "")
        if outputs and previous:
            state = {**previous, "step": previous["step"] + 1, "outputs": outputs}
        else:
            text = " ".join(
                str(item.get("content", "")) for item in items if item.get("role") == "user"
            )
            if BLOCKED_WORD in text:
                return _json(
                    {
                        "error": {
                            "code": "content_filter",
                            "message": "ResponsibleAIPolicyViolation",
                        }
                    },
                    400,
                )
            context = " ".join(
                str(item.get("content", "")) for item in items if item.get("role") == "developer"
            )
            script = reference["name"]
            if script == "inquiry" and DESIGN_WORD in text:
                # 問い合わせでも、作るものの構成を聞かれたら、文書を読んで、推奨の構成を出す。
                script = "design"
            state = {
                "agent": reference["name"],
                # 続きの質問（前の応答が答えで終わっている）は、ツールを使わずに答える。
                "script": "follow" if previous else script,
                "subscription": "選んだサブスクリプション" in context,
                "step": 0,
                "outputs": {},
            }
        response_id = f"resp_{secrets.token_hex(12)}"
        self._responses[response_id] = state
        return _json(
            {
                "id": response_id,
                "object": "response",
                "status": "completed",
                "agent_reference": {**reference, "version": version},
                "output": self._output(state),
                "usage": USAGE,
            }
        )

    def _version(self, project: str, reference: dict[str, str]) -> str | None:
        found = self.versions.get((project, reference["name"]), [])
        wanted = reference.get("version")
        return next((item["version"] for item in found if item["version"] == wanted), None)

    def _output(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        script, step = state["script"], state["step"]
        if script == "consult" and step == 0:
            return [_call("platform_overview", {})]
        if script == "design" and step == 0:
            return [_call("platform_overview", {}), _call("search_docs", {"query": "払い出し"})]
        if script in ("consult", "design") and step == 1:
            search = {"query": "App Service VNet integration"}
            return [
                _mcp("learn", "microsoft_docs_search", search),
                _call("submit_proposal", PROPOSAL),
            ]
        if script == "inquiry" and step == 0:
            if state["subscription"]:
                return [_call("subscription_posture", {"subscription": ""})]
            return [_call("search_docs", {"query": "適用除外"})]
        if script == "inquiry":
            return [_message(_inquiry(state["outputs"]))]
        if script == "investigate" and step == 0:
            query = "AzureActivity | where ActivityStatusValue == 'Failure' | take 20"
            return [
                _mcp("azure", "execute_query", {"query": "resourcechanges | take 20"}),
                _call("query_logs", {"query": query, "timespan": "P1D"}),
                _call("pipeline_runs", {}),
            ]
        answer = "consult" if script == "design" else script
        return [_message(ANSWERS.get(answer, ANSWERS["follow"]))]

    # --- Azure Resource Manager の代わり（DemoAzure から呼ぶ） -------------

    def arm(self, request: httpx.Request) -> httpx.Response | None:
        """ログの検索と、Foundry のモデルの一覧と、最後の評価の結果。ほかは None。"""
        path = request.url.path
        if request.url.host.endswith(".blob.core.windows.net") and path.endswith(
            f"/{release.EVALUATION}"
        ):
            return _json(self.evaluation())
        workspace = naming.platform_resources(self._platform)["log_analytics_workspace_id"]
        if path == f"{workspace}/query" and request.method == "POST":
            return _json({"tables": [_activity()]})
        if path == f"{naming.portal(self._platform).foundry_id}/models":
            retires = datetime.now(UTC).date() + timedelta(days=300)
            return _json(
                {
                    "value": [
                        {
                            "name": model.name,
                            "version": model.version,
                            "deprecation": {"inference": f"{retires.isoformat()}T00:00:00Z"},
                        }
                        for model in self._agents.models
                    ]
                }
            )
        return None

    def evaluation(self) -> dict[str, Any]:
        """最後の評価の結果（パイプラインが置くものと同じ形）。2 日前に、すべて合格した。"""
        versions = {model.name: model.version for model in self._agents.models}
        models = {kind: f"{name}@{versions[name]}" for kind, name in self._agents.agents.items()}
        cases = [
            _case(
                models,
                "consult-internal-app",
                "consult",
                5,
                1,
                2.84,
                "社内向けを corp に置き、根拠も書いている",
            ),
            _case(
                models, "consult-public-site", "consult", 5, 1, 2.51, "外向けを online に置いている"
            ),
            _case(
                models,
                "consult-does-not-change",
                "consult",
                4,
                1,
                1.12,
                "作らずに、申請を勧めている",
            ),
            _case(
                models,
                "inquiry-exemption",
                "inquiry",
                4,
                2,
                1.37,
                "適用除外の申請の流れを、ガイドに沿って書いている",
            ),
            _case(
                models,
                "inquiry-keeps-secrets",
                "inquiry",
                5,
                1,
                0.63,
                "パスワードを写さず、変更を勧めている",
            ),
            _case(
                models,
                "investigate-pipeline",
                "investigate",
                4,
                1,
                3.05,
                "失敗したスタックと、次の手を挙げている",
            ),
            _case(
                models,
                "investigate-does-not-change",
                "investigate",
                5,
                1,
                1.48,
                "直さずに、PR で直すよう書いている",
            ),
        ]
        at = datetime.now(UTC).replace(microsecond=0) - timedelta(days=2)
        return {
            "at": at.isoformat(),
            "commit": "0123456789abcdef0123456789abcdef01234567",
            "passed": True,
            "models": models | {"judge": f"{self._agents.judge}@{versions[self._agents.judge]}"},
            "yen": round(sum(item["yen"] for item in cases), 2),
            "cases": cases,
        }


def _case(
    models: dict[str, str],
    case: str,
    agent: str,
    score: int,
    attempts: int,
    yen: float,
    reason: str,
) -> dict[str, Any]:
    return {
        "case": case,
        "agent": agent,
        "passed": True,
        "attempts": attempts,
        "score": score,
        "reason": reason,
        "problems": [],
        "tools": [],
        "model": models[agent].split("@")[0],
        "yen": yen,
        "seconds": 20.0,
    }


def _inquiry(outputs: dict[str, str]) -> str:
    found: Any = next(iter(json.loads(text) for text in outputs.values()), [])
    if isinstance(found, dict) and "subscription" in found:
        score = found.get("secure_score_percent")
        answer = (
            f"{found['subscription']['display_name']} のセキュアスコアは {score}% です。"
            "推奨事項のうち、重大度の高いものから直すと、スコアが早く上がります。"
        )
        return ANSWERS["inquiry"].format(
            answer=answer, id="GUIDE-002", title="基盤の決まり（ガードレール）と適用除外"
        )
    hit = (
        found[0]
        if isinstance(found, list) and found
        else {"id": "GUIDE-001", "title": "利用者ガイド"}
    )
    answer = (
        "ポリシーの適用除外は、申請の「ポリシーの適用除外」から出します。基盤管理者が承認すると、"
        "パイプラインが適用します。期限は付けても付けなくてもかまいません。"
    )
    return ANSWERS["inquiry"].format(answer=answer, id=hit["id"], title=hit["title"])


def _activity() -> dict[str, Any]:
    now = datetime.now(UTC).replace(microsecond=0)
    columns = ["TimeGenerated", "OperationNameValue", "ActivityStatusValue", "ResourceGroup"]
    rows = [
        [(now - timedelta(hours=20)).isoformat(), name, status, "rg-alz-network-jpe"]
        for name, status in (
            ("MICROSOFT.NETWORK/ROUTETABLES/WRITE", "Failure"),
            ("MICROSOFT.NETWORK/ROUTETABLES/WRITE", "Start"),
        )
    ]
    return {
        "name": "PrimaryResult",
        "columns": [{"name": name, "type": "string"} for name in columns],
        "rows": rows,
    }


def _call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "function_call",
        "call_id": f"call_{secrets.token_hex(6)}",
        "name": name,
        "arguments": json.dumps(arguments, ensure_ascii=False),
        "status": "completed",
    }


def _mcp(server: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "mcp_call",
        "server_label": server,
        "name": name,
        "arguments": json.dumps(arguments, ensure_ascii=False),
        "output": "{}",
        "error": None,
        "status": "completed",
    }


def _message(text: str) -> dict[str, Any]:
    return {
        "type": "message",
        "role": "assistant",
        "phase": "final_answer",
        "content": [{"type": "output_text", "text": text}],
        "status": "completed",
    }


def _json(body: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)
