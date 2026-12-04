"""상담 한 턴에서 바꾸기 판정과 답 생성을 동시에 돌려도 결과가 차례로 부를 때와 같은지. 외부 호출은 가짜입니다."""

import threading
import time

import pytest

from app.domains.hardware.pc_consultation import advisor, designer, service


def _preference(**changes):
    return designer.Preference(
        **({"category": None, "requirement": "", "clarification": ""} | changes)
    )


@pytest.fixture
def wired(monkeypatch):
    monkeypatch.setattr(designer, "enabled", lambda: True)
    calls = {"answer_started": threading.Event(), "release": threading.Event(), "advise": 0}

    def advise(question, context, history):
        calls["advise"] += 1
        calls["answer_started"].set()
        calls["release"].wait(5)
        return {"text": f"답: {question}", "sources": []}

    monkeypatch.setattr(advisor, "advise", advise)
    return calls


def test_answer_runs_while_judgment_is_still_working(monkeypatch, wired):
    def judge(schema, instruction, data):
        # 판정이 끝나기 전에 답 생성이 이미 시작돼 있어야 합니다.
        assert wired["answer_started"].wait(5)
        wired["release"].set()
        return _preference()

    monkeypatch.setattr(designer, "generate", judge)
    assert service.chat("파워는 몇 와트면 돼요?", None, {}, []) == {
        "text": "답: 파워는 몇 와트면 돼요?",
        "sources": [],
    }


def test_clarification_returns_without_waiting_for_the_answer(monkeypatch, wired):
    monkeypatch.setattr(
        designer, "generate", lambda *_: _preference(clarification="어떤 용도로 쓰세요?")
    )
    started = time.monotonic()
    result = service.chat("그거 말고 더 좋은 걸로 바꿔 줘", None, {}, [])
    assert result == {"text": "어떤 용도로 쓰세요?", "sources": []}
    assert time.monotonic() - started < 2  # 답 생성은 release 전까지 막혀 있습니다.
    wired["release"].set()


def test_clarification_is_dropped_when_nothing_is_being_changed(monkeypatch, wired):
    def judge(*_):
        wired["release"].set()
        return _preference(clarification="어떤 용도로 쓰세요?")

    monkeypatch.setattr(designer, "generate", judge)
    result = service.chat("파워는 몇 와트면 돼요?", None, {}, [])
    assert result == {"text": "답: 파워는 몇 와트면 돼요?", "sources": []}


def test_survey_preview_skips_the_judgment(monkeypatch, wired):
    monkeypatch.setattr(
        designer, "generate", lambda *_: pytest.fail("설문을 채우는 중에는 판정하지 않습니다.")
    )
    wired["release"].set()
    survey = {"budget": 1_500_000, "purposes": ["gaming"], "_preview": True}
    assert service.chat("파워는 몇 와트면 돼요?", survey, {}, [])["text"].startswith("답:")


def test_change_request_keeps_the_same_reply(monkeypatch, wired):
    monkeypatch.setattr(
        designer,
        "generate",
        lambda *_: _preference(category="gpu", requirement="RTX 5070 Ti 이상"),
    )
    result = service.chat("그래픽카드를 RTX 5070 Ti 이상으로 바꿔 줘", None, {}, [])
    wired["release"].set()
    assert result == {
        "text": "RTX 5070 Ti 이상 조건으로 후보를 다시 확인할게요.",
        "sources": [],
        "_preferences": {"gpu": "RTX 5070 Ti 이상"},
    }


def test_judgment_failure_is_raised_as_before(monkeypatch, wired):
    def fail(*_):
        raise advisor.AdvisorError("설계 AI 연결이 필요합니다.")

    monkeypatch.setattr(designer, "generate", fail)
    with pytest.raises(advisor.AdvisorError):
        service.chat("파워는 몇 와트면 돼요?", None, {}, [])
    wired["release"].set()


def test_answer_failure_is_raised_when_judgment_passes(monkeypatch):
    monkeypatch.setattr(designer, "enabled", lambda: True)
    monkeypatch.setattr(designer, "generate", lambda *_: _preference())

    def broken(*_):
        raise advisor.AdvisorError("상담 모델 응답이 없습니다.")

    monkeypatch.setattr(advisor, "advise", broken)
    with pytest.raises(advisor.AdvisorError):
        service.chat("파워는 몇 와트면 돼요?", None, {}, [])


def test_judgment_input_is_a_copy_taken_before_the_answer_starts(monkeypatch, wired):
    survey_preferences = {"cpu": "AMD"}
    seen = {}

    def judge(schema, instruction, data):
        seen.update(data)
        wired["release"].set()
        return _preference()

    monkeypatch.setattr(designer, "generate", judge)
    monkeypatch.setattr(service, "_answer", lambda *_: {"text": "답", "sources": []})
    survey = {"budget": 1_500_000, "purposes": ["gaming"], "_preferences": survey_preferences}
    service.chat("파워는 몇 와트면 돼요?", survey, {}, [])
    assert seen["preferences"] == {"cpu": "AMD"}
    assert seen["preferences"] is not survey_preferences
    assert seen["budget_krw"] == 1_500_000
