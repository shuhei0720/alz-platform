"""見本のデータでの起動。画面の帯の言葉と、見本の Azure が答える言語（ADR-0048）。"""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from alzkit.arm import ARM_ENDPOINT
from alzportal import demo, i18n
from alzportal.demo_insights import SHARED_KEY

from .conftest import sign_in

STORAGE_SHARED_KEY = "1c5de8e1-f68d-6a17-e0d2-ec259c42768c"
APP_LOGS = "00c6d40b-e990-6acf-d4f3-471e747a27c4"


def test_demo_controls_are_labelled_in_the_language_of_the_screen(client: TestClient) -> None:
    sign_in(client, "tanaka")
    english = client.get("/api/session", headers={"Accept-Language": "en"}).json()["demo"]
    japanese = client.get("/api/session").json()["demo"]

    assert [persona["label"] for persona in english["personas"]] == [
        "User (owner of the sales portal)",
        "User (developer of the recruiting site)",
        "Platform administrator",
        "Person without a subscription",
    ]
    assert [state["label"] for state in english["states"]] == [
        "Platform deployed",
        "No platform",
        "Initial setup not done",
    ]
    assert japanese["personas"][2]["label"] == "基盤管理者"
    assert japanese["states"][0]["label"] == "基盤がある"
    # 人の名前は、見本のデータなので、訳さない。
    assert [p["name"] for p in english["personas"]] == [p["name"] for p in japanese["personas"]]
    assert english["personas"][0]["name"] == "佐藤 花子"


def test_unknown_state_is_refused_in_the_language_of_the_screen(client: TestClient) -> None:
    refused = client.post("/api/demo/state", json={"state": "x"}, headers={"Accept-Language": "en"})

    assert refused.status_code == 400
    assert refused.json()["detail"] == "State must be one of deployed, none, setup: x"


def test_every_demo_label_has_both_languages() -> None:
    for language in i18n.LANGUAGES:
        with i18n.using(language):
            assert set(demo.state_labels()) == set(demo.STATES), language
            assert all(persona.label for persona in demo.PERSONAS), language


def _ask(azure: demo.DemoAzure, path: str, language: str | None) -> httpx.Response:
    headers = {"Accept-Language": language} if language else {}
    with httpx.Client(base_url=ARM_ENDPOINT, transport=azure.transport()) as client:
        return client.get(path, headers=headers)


def test_demo_azure_answers_in_the_language_it_is_asked_for(azure: demo.DemoAzure) -> None:
    """本物の Azure と同じく、推奨事項とポリシーの定義の文は、Accept-Language の言語で返す。"""
    assessment = f"/providers/Microsoft.Security/assessmentMetadata/{STORAGE_SHARED_KEY}"
    definition = f"/providers/Microsoft.Authorization/policyDefinitions/{SHARED_KEY}"

    def name(path: str, language: str | None) -> str:
        return _ask(azure, path, language).json()["properties"]["displayName"]

    assert name(assessment, "ja-JP") == (
        "ストレージ アカウントでは、共有キーによるアクセスを禁止する必要がある"
    )
    assert name(assessment, "en-US") == "Storage accounts should prevent shared key access"
    assert name(definition, "ja-JP") == (
        "ストレージ アカウントでは、共有キーによるアクセスを禁止する必要がある"
    )
    assert name(definition, "en-US") == "Storage accounts should prevent shared key access"
    # 言語を頼まなければ、英語。
    assert name(definition, None) == "Storage accounts should prevent shared key access"


def test_recommendation_without_a_translation_is_only_in_english(azure: demo.DemoAzure) -> None:
    path = f"/providers/Microsoft.Security/assessmentMetadata/{APP_LOGS}"

    assert _ask(azure, path, "ja-JP").status_code == 404
    found = _ask(azure, path, "en-US").json()["properties"]
    assert found["displayName"] == "Diagnostic logs in App Service should be enabled"
