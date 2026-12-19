"""セキュリティ、準拠、推奨事項。Defender for Cloud、Azure Policy、Azure Advisor が見つけたものを、
サブスクリプションごとにまとめる（FR-PRT-16）。

読むのは Azure Resource Graph。ポリシーの定義の名前だけは、定義を 1 つずつ読む
（Resource Graph には、組み込みの定義が入っていない。定義は変わらないので、1 日覚える）。
説明と対策の手順は、Azure が持っている文（英語）を、そのまま返す。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from typing import Any

from alzkit import exemptions, naming
from alzkit.arm import ArmClient
from alzkit.config import Platform
from alzportal.cache import TtlCache
from alzportal.directory import LandingZones, Subscription

POLICY_DEFINITION_API = "2025-03-01"

# 問い合わせの先頭の注釈は、見本のデータでの起動が、どの問い合わせかを見分けるのに使う。
SCORES_QUERY = """// alzportal:scores
securityresources
| where type == 'microsoft.security/securescores' and name == 'ascScore'
| project subscriptionId, current = todouble(properties.score.current),
          max = todouble(properties.score.max)"""

UNHEALTHY_QUERY = """// alzportal:unhealthy
securityresources
| where type == 'microsoft.security/assessments' and properties.status.code == 'Unhealthy'
| summarize total = dcount(name) by subscriptionId,
            severity = tolower(tostring(properties.metadata.severity))"""

NONCOMPLIANT_COUNT = """// alzportal:noncompliant-count
policyresources
| where type == 'microsoft.policyinsights/policystates'
| where properties.complianceState == 'NonCompliant'
| summarize total = dcount(strcat(tostring(properties.policyAssignmentId), '|',
            tostring(properties.policyDefinitionReferenceId), '|',
            tostring(properties.policyDefinitionId))) by subscriptionId"""

_ADVISOR = """advisorresources
| where type == 'microsoft.advisor/recommendations'
| where properties.category != 'Security'
| where isnull(properties.suppressionIds) or array_length(properties.suppressionIds) == 0"""

ADVISOR_COUNT = f"""// alzportal:advisor-count
{_ADVISOR}
| summarize total = count() by subscriptionId"""

SECURITY_QUERY = """// alzportal:security
securityresources
| where type == 'microsoft.security/assessments' and properties.status.code == 'Unhealthy'
| project key = name, title = tostring(properties.displayName),
          severity = tolower(tostring(properties.metadata.severity)),
          description = tostring(properties.metadata.description),
          remediation = tostring(properties.metadata.remediationDescription),
          resource = tostring(properties.resourceDetails.Id),
          link = tostring(properties.links.azurePortal)"""

CONTROLS_QUERY = """// alzportal:controls
securityresources
| where type == 'microsoft.security/securescores/securescorecontrols'
| project name = tostring(properties.displayName),
          current = todouble(properties.score.current), max = todouble(properties.score.max),
          unhealthy = toint(properties.unhealthyResourceCount),
          assessments = properties.definition.properties.assessmentDefinitions"""

NONCOMPLIANT_QUERY = """// alzportal:noncompliant
policyresources
| where type == 'microsoft.policyinsights/policystates'
| where properties.complianceState == 'NonCompliant'
| summarize resources = make_set(tostring(properties.resourceId), 20),
            total = dcount(tostring(properties.resourceId))
            by assignment = tostring(properties.policyAssignmentName),
               scope = tostring(properties.policyAssignmentScope),
               definition = tolower(tostring(properties.policyDefinitionId)),
               reference = tostring(properties.policyDefinitionReferenceId),
               effect = tolower(tostring(properties.policyDefinitionAction))"""

ASSIGNMENTS_QUERY = """// alzportal:assignments
policyresources
| where type == 'microsoft.authorization/policyassignments'
| project id = tolower(id), title = tostring(properties.displayName),
          description = tostring(properties.description),
          messages = properties.nonComplianceMessages"""

ADVISOR_QUERY = f"""// alzportal:advisor
{_ADVISOR}
| project category = tostring(properties.category), impact = tolower(tostring(properties.impact)),
          problem = tostring(properties.shortDescription.problem),
          solution = tostring(properties.shortDescription.solution),
          resource = tostring(properties.resourceMetadata.resourceId),
          learn = tostring(properties.learnMoreLink)"""

# 定期通知の対象（FR-PRT-17）。Defender for Cloud の重大度「高」の推奨事項と、重要と定めた
# ポリシーの非準拠。
HIGH_QUERY = """// alzportal:high
securityresources
| where type == 'microsoft.security/assessments' and properties.status.code == 'Unhealthy'
| where tolower(tostring(properties.metadata.severity)) == 'high'
| summarize total = dcount(tostring(properties.resourceDetails.Id))
            by subscriptionId, key = name, title = tostring(properties.displayName)"""

ASSIGNMENT_COUNT = """// alzportal:assignment-count
policyresources
| where type == 'microsoft.policyinsights/policystates'
| where properties.complianceState == 'NonCompliant'
| summarize total = dcount(tostring(properties.resourceId))
            by subscriptionId, scope = tostring(properties.policyAssignmentScope),
               assignment = tostring(properties.policyAssignmentName)"""

_SEVERITY = {"high": 0, "medium": 1, "low": 2}
# 効果の並べ方。作成や変更を止めるものを先に。
_EFFECT = {"deny": 0, "denyaction": 0, "modify": 1, "deployifnotexists": 1}
ADVISOR_CATEGORIES = {
    "Cost": "費用",
    "HighAvailability": "信頼性",
    "Performance": "性能",
    "OperationalExcellence": "運用",
}


class Posture:
    def __init__(
        self,
        platform: Platform,
        arm: ArmClient,
        landing_zones: LandingZones,
        *,
        remember: float = 600,
    ) -> None:
        self._arm = arm
        self._landing_zones = landing_zones
        self._root = naming.management_group_ids(platform)["root"]
        self._prefix = f"{platform.root_id}-"
        self._remembered = TtlCache(remember)
        self._definitions = TtlCache(24 * 3600)

    def forget(self) -> None:
        self._remembered.clear()

    def summary(self) -> dict[str, dict[str, Any]]:
        """サブスクリプションごとの要約。スコア（%）と、重大度「高」、非準拠、Advisor の件数。"""

        def load() -> dict[str, dict[str, Any]]:
            queries = (SCORES_QUERY, UNHEALTHY_QUERY, NONCOMPLIANT_COUNT, ADVISOR_COUNT)
            with ThreadPoolExecutor(max_workers=len(queries)) as pool:
                scores, unhealthy, noncompliant, advisor = pool.map(self._graph, queries)
            found: dict[str, dict[str, Any]] = defaultdict(
                lambda: {"score": None, "high": 0, "noncompliant": 0, "advisor": 0}
            )
            for row in scores:
                found[row["subscriptionId"]]["score"] = _percentage(row)
            for row in unhealthy:
                if row["severity"] == "high":
                    found[row["subscriptionId"]]["high"] = row["total"]
            for row in noncompliant:
                found[row["subscriptionId"]]["noncompliant"] = row["total"]
            for row in advisor:
                found[row["subscriptionId"]]["advisor"] = row["total"]
            return dict(found)

        return self._remembered.get("summary", load)

    def security(self, subscription_id: str) -> dict[str, Any]:
        """セキュアスコアと、満たしていない推奨事項。重大度の高い順。"""

        def load() -> dict[str, Any]:
            only = [subscription_id]
            scores = self._arm.graph(SCORES_QUERY, subscriptions=only)
            controls = self._arm.graph(CONTROLS_QUERY, subscriptions=only)
            # 推奨事項が、どのコントロール（点数のまとまり）に数えられるか。
            control_of = {
                str(assessment["id"]).rsplit("/", 1)[-1]: control
                for control in controls
                for assessment in control.get("assessments") or []
            }
            found: dict[str, dict[str, Any]] = {}
            for row in self._arm.graph(SECURITY_QUERY, subscriptions=only):
                control = control_of.get(row["key"])
                item = found.setdefault(
                    row["key"],
                    {
                        "key": row["key"],
                        "title": row["title"],
                        "severity": row["severity"],
                        "description": plain(row["description"]),
                        "remediation": plain(row["remediation"]),
                        "link": f"https://{row['link']}" if row["link"] else "",
                        "control": control["name"] if control else "",
                        # このコントロールを満たすと増える点数。同じコントロールの推奨事項で、共通。
                        "gain": (control["max"] - control["current"]) if control else 0.0,
                        "resources": [],
                    },
                )
                item["resources"].append(row["resource"])
            return {
                "score": (
                    {**_score(scores[0]), "percentage": _percentage(scores[0])} if scores else None
                ),
                "controls": [
                    {key: control[key] for key in ("name", "current", "max", "unhealthy")}
                    for control in sorted(controls, key=lambda c: c["current"] - c["max"])
                    if control["max"] > 0
                ],
                "recommendations": sorted(
                    found.values(),
                    key=lambda item: (_SEVERITY.get(item["severity"], 3), -item["gain"]),
                ),
            }

        return self._remembered.get(("security", subscription_id), load)

    def compliance(self, subscription: Subscription) -> dict[str, Any]:
        """ポリシーの非準拠と、いま効いている適用除外。"""
        definition = self._landing_zones().get(subscription.landing_zone, {})
        return {
            "groups": self._noncompliant(subscription.id),
            # 適用除外は、払い出しの定義に書いたもののうち、期限が来ていないもの。
            "exemptions": [
                dict(item) for item in exemptions.active(definition, exemptions.today())
            ],
        }

    def _noncompliant(self, subscription_id: str) -> list[dict[str, Any]]:
        """割り当てごとにまとめた非準拠。止めるもの（拒否）を先に。"""

        def load() -> list[dict[str, Any]]:
            rows = self._arm.graph(NONCOMPLIANT_QUERY, subscriptions=[subscription_id])
            assignments = self._assignments()
            definitions = self._names({row["definition"] for row in rows})
            groups: dict[str, dict[str, Any]] = {}
            for row in rows:
                assignment_id = (
                    f"{row['scope']}/providers/Microsoft.Authorization/policyAssignments/"
                    f"{row['assignment']}"
                ).lower()
                assigned = assignments.get(assignment_id, {})
                group = groups.setdefault(
                    assignment_id,
                    {
                        "name": row["assignment"],
                        "title": assigned.get("title") or row["assignment"],
                        "description": assigned.get("description", ""),
                        # 適用除外の申請に書く形（<管理グループ>/<割り当ての名前>）。
                        # 基盤が割り当てたものでなければ、空文字（申請では除外できない）。
                        "exemptable": self._exemptable(row["scope"], row["assignment"]),
                        "items": [],
                    },
                )
                definition = definitions.get(row["definition"], {})
                group["items"].append(
                    {
                        "reference": row["reference"],
                        "title": definition.get("title") or row["reference"] or row["assignment"],
                        "description": definition.get("description", ""),
                        "effect": row["effect"],
                        "message": _message(assigned.get("messages"), row["reference"]),
                        "total": row["total"],
                        "resources": sorted(row["resources"]),
                    }
                )
            for group in groups.values():
                group["items"].sort(
                    key=lambda item: (_EFFECT.get(item["effect"], 2), -item["total"])
                )
            return sorted(
                groups.values(),
                key=lambda group: (_EFFECT.get(group["items"][0]["effect"], 2), group["title"]),
            )

        return self._remembered.get(("compliance", subscription_id), load)

    def advisor(self, subscription_id: str) -> dict[str, Any]:
        """Azure Advisor の推奨事項。セキュリティの分は、セキュリティの画面に出るので、除く。"""

        def load() -> dict[str, Any]:
            found: dict[tuple[str, str], dict[str, Any]] = {}
            for row in self._arm.graph(ADVISOR_QUERY, subscriptions=[subscription_id]):
                item = found.setdefault(
                    (row["category"], row["problem"]),
                    {
                        "category": ADVISOR_CATEGORIES.get(row["category"], row["category"]),
                        "impact": row["impact"],
                        "problem": row["problem"],
                        "solution": row["solution"],
                        "learn": row["learn"],
                        "resources": [],
                    },
                )
                if row["resource"]:
                    item["resources"].append(row["resource"])
            return {
                "recommendations": sorted(
                    found.values(),
                    key=lambda item: (_SEVERITY.get(item["impact"], 3), item["category"]),
                )
            }

        return self._remembered.get(("advisor", subscription_id), load)

    def risks(self, policies: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        """サブスクリプションごとの、リスクの高い項目（定期通知の対象）。

        Defender for Cloud の重大度「高」の推奨事項と、`policies`（<管理グループ>/
        <割り当ての名前>）の非準拠。項目は `kind`（security か policy）、`key`、`title`、
        `total`（該当するリソースの数）。
        """
        with ThreadPoolExecutor(max_workers=2) as pool:
            high, counts = pool.map(self._graph, (HIGH_QUERY, ASSIGNMENT_COUNT))
        found: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in high:
            found[row["subscriptionId"]].append(
                {
                    "kind": "security",
                    "key": row["key"],
                    "title": row["title"],
                    "total": row["total"],
                }
            )
        wanted = set(policies)
        assignments = self._assignments() if wanted else {}
        for row in counts:
            name = self._exemptable(row["scope"], row["assignment"])
            if name not in wanted:
                continue
            assignment_id = (
                f"{row['scope']}/providers/Microsoft.Authorization/policyAssignments/"
                f"{row['assignment']}"
            ).lower()
            title = assignments.get(assignment_id, {}).get("title") or row["assignment"]
            found[row["subscriptionId"]].append(
                {"kind": "policy", "key": name, "title": title, "total": row["total"]}
            )
        return dict(found)

    # --- 内部 -----------------------------------------------------------------

    def _graph(self, query: str) -> list[dict[str, Any]]:
        return self._arm.graph(query, management_groups=[self._root])

    def _assignments(self) -> dict[str, dict[str, Any]]:
        def load() -> dict[str, dict[str, Any]]:
            return {row["id"]: row for row in self._graph(ASSIGNMENTS_QUERY)}

        return self._remembered.get("assignments", load)

    def _names(self, definition_ids: set[str]) -> dict[str, dict[str, str]]:
        """ポリシーの定義の、表示名と説明。"""

        def read(definition_id: str) -> dict[str, str]:
            def load() -> dict[str, str]:
                found = self._arm.get_or_none(definition_id, POLICY_DEFINITION_API)
                properties = (found or {}).get("properties", {})
                return {
                    "title": properties.get("displayName", ""),
                    "description": properties.get("description", ""),
                }

            return self._definitions.get(definition_id, load)

        wanted = sorted(definition_ids)
        with ThreadPoolExecutor(max_workers=8) as pool:
            return dict(zip(wanted, pool.map(read, wanted), strict=True))

    def _exemptable(self, scope: str, assignment: str) -> str:
        group = scope.rsplit("/", 1)[-1]
        if "/managementgroups/" not in scope.lower():
            return ""
        if group == self._root:
            return f"root/{assignment}"
        return (
            f"{group.removeprefix(self._prefix)}/{assignment}"
            if group.startswith(self._prefix)
            else ""
        )


def plain(html: str) -> list[str]:
    """Azure の説明文（HTML）を、行の並びにする。箇条書きは、行の頭に「・」を付ける。"""
    reader = _Lines()
    reader.feed(html or "")
    reader.close()
    return reader.lines()


_BREAKS = frozenset({"br", "p", "div", "ol", "ul", "li"})


class _Lines(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._found: list[str] = [""]

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in _BREAKS:
            self._found.append("・" if tag == "li" else "")

    def handle_endtag(self, tag: str) -> None:
        if tag in _BREAKS:
            self._found.append("")

    def handle_data(self, data: str) -> None:
        self._found[-1] += data

    def lines(self) -> list[str]:
        cleaned = (" ".join(line.split()) for line in self._found)
        return [line for line in cleaned if line not in ("", "・")]


def _score(row: Mapping[str, Any]) -> dict[str, float]:
    return {"current": row["current"], "max": row["max"]}


def _percentage(row: Mapping[str, Any]) -> int | None:
    """スコア（%）。採点できるものが 1 つもなければ None。"""
    return round(row["current"] / row["max"] * 100) if row["max"] else None


def _message(messages: Any, reference: str) -> str:
    """割り当てに書いてある、非準拠のときのメッセージ。ポリシーごとのものがあれば、それを使う。"""
    found = {
        (message.get("policyDefinitionReferenceId") or ""): message.get("message", "")
        for message in messages or []
    }
    return str(found.get(reference) or found.get("", ""))
