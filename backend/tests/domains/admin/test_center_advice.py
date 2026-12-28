# ruff: noqa: F811  (pytest fixture 를 다른 시험 파일에서 가져온다)
"""센터장 조언: 자료로 의견을 내는지, 예측을 함부로 하지 않는지, AI 에 무엇을 보내는지."""

import json

import pytest
from test_admin_api import client, login  # noqa: F401

from app.admin import center, center_advice, llm

CHAT = "/api/admin/center/chat"


@pytest.fixture(autouse=True)
def ai_off(monkeypatch):
    # 시험은 어떤 PC 의 .env 로도 바깥 AI 를 부르지 않는다
    monkeypatch.setattr(center, "ai_enabled", lambda: False)


def ask(client, message, history=()):
    response = client.post(CHAT, json={"message": message, "history": list(history)})
    assert response.status_code == 200, response.text
    return response.json()


def test_forecast_needs_enough_weeks_and_picks_the_smallest_error():
    assert center_advice.forecast([0, 0, 0, 0, 3, 4, 5, 6]) is None
    rising = center_advice.forecast([2, 4, 6, 8, 10, 12, 14, 16])
    assert rising["방식"] == "추세" and rising["다음 7일 예상 판매"] == 18
    assert rising["평균 오차"] == 0
    assert center_advice.forecast([5] * 8)["다음 7일 예상 판매"] == 5


def test_hearsay_about_a_category_gets_an_opinion(client):
    login(client, "admin_bw")
    answer = ask(client, "저번에 김사장이 CPU 리스트를 바꿔서 판매전략을 디벨롭 하라던데")
    assert "CPU 분야는" in answer["reply"] and "제 의견은" in answer["reply"]
    assert "제 기록에 없어서" in answer["reply"]
    assert "최근 30일 판매" in answer["basis"]


def test_policy_question_quotes_the_company_document(client):
    login(client, "admin_bw")
    answer = ask(client, "반품은 며칠 안에 받아 줘야 해?")
    assert "교환·반품 정책" in answer["reply"] and len(answer["basis"]) == 1


def test_unknown_talk_says_what_can_be_asked(client):
    login(client, "admin_bw")
    assert "답하기 어렵습니다" in ask(client, "점심 뭐 먹지")["reply"]


def test_ai_gets_data_without_contacts_and_made_up_numbers_are_marked(client, monkeypatch):
    sent = {}

    def fake(name, instructions, payload, schema, **_):
        sent.update(payload)
        return {"reply": "제 의견은 유지입니다. 98765개 팔렸습니다."}, "openai:test"

    monkeypatch.setattr(center, "ai_enabled", lambda: True)
    monkeypatch.setattr(llm, "structured", fake)
    login(client, "admin_bw")
    answer = ask(
        client,
        "010-1234-5678 손님이 CPU 를 물어요",
        [{"role": "me", "text": "a@b.com 에 보냈어"}],
    )
    body = json.dumps(sent, ensure_ascii=False)
    assert "010-1234-5678" not in body and "a@b.com" not in body and "최근 상담 요약" not in body
    assert sent["study"]["focus"][0]["분야"] == "CPU" and sent["study"]["overall"]
    assert answer["by"] == "openai:test" and "확인되지 않은 숫자: 98765" in answer["reply"]


def test_ai_failure_falls_back_to_the_rule_answer(client, monkeypatch):
    def broken(*_, **__):
        raise llm.AgentModelError("끊김")

    monkeypatch.setattr(center, "ai_enabled", lambda: True)
    monkeypatch.setattr(llm, "structured", broken)
    login(client, "admin_bw")
    answer = ask(client, "CPU 목록을 바꾸면 어떨까?")
    assert answer["by"] == "local-rules" and "제 의견은" in answer["reply"]
