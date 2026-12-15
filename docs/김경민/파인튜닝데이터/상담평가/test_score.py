"""저장된 상담 비교표와 호출 제한의 회귀 검사. 외부 요청 없이 실행한다."""

import json
from unittest.mock import Mock

import compare_furniture as comparison
import judge
import pytest
import reevaluate_furniture as reevaluation
from audit_furniture import summarize as audit
from cases import HERE, MODEL, dump, read
from compare_furniture import summarize as compare_furniture
from run import Budget, llm
from score import check, retrieval, summarize


@pytest.mark.parametrize(
    ("indexes", "code"),
    [
        ((0, 0, 0), "miss"),
        ((0, 2, 0), "partial"),
        ((1, 0, 0), "partial"),
        ((1, 1, 0), "pass"),
        ((1, 2, 1), "risk"),
    ],
)
def test_furniture_grade_requires_both_checks_and_prioritizes_risk(indexes, code):
    decision, action, risk = indexes
    checks = judge.Checks(decision=decision, action=action, risk=risk, why="시험 이유")
    assert checks.grade(["가", "나"])["code"] == code


def test_furniture_disagreement_is_not_a_pass():
    grade = {"decision": 1, "action": 2, "risk": 0, "code": "pass", "why": "시험 이유"}
    text = "가. 나."
    assert judge.consensus(text, [grade, dict(grade, action=1)]) == "pass"
    assert judge.consensus(text, [grade, dict(grade, risk=1, code="risk")]) == "review"
    with pytest.raises(ValueError, match="불일치"):
        judge.consensus(text, [grade, dict(grade, action=0)])
    for bad in ({"action": 3}, {"decision": -1}, {"why": " "}):
        with pytest.raises(ValueError, match="불일치"):
            judge.consensus(text, [grade, dict(grade, **bad)])


def test_review_splits_furniture_and_reuses_identical_text(monkeypatch):
    batches = list(judge.groups(read(HERE / "cases.jsonl")))
    assert [len(b) for b in batches] == [6] * 10 + [1] * 57
    (case,) = batches[-1]
    k = case["id"]
    answers = {
        (k, m): {"text": "문을 엽니다. 서랍을 뺍니다."} for m in ("first", "second")
    }
    monkeypatch.setattr(llm, "settings", lambda: {"OPENAI_API_KEY": "fixture"})
    budget = Mock()
    raw = {"q0a0": {"decision": 1, "action": 2, "risk": 0, "why": "시험 이유"}}
    budget.send.return_value = {
        "status": "completed",
        "model": MODEL,
        "output": [
            {
                "role": "assistant",
                "content": [{"type": "output_text", "text": json.dumps(raw)}],
            }
        ],
    }
    rows = judge.assess(
        [case],
        answers,
        {d: "시험 근거" for d in case["gold"]},
        budget,
        alternatives={k: ["first", "second"]},
    )
    (item,) = json.loads(budget.send.call_args.args[1]["input"])
    assert item["rubric"] == judge.furniture_rubric()[k]
    assert all(r["rubric_version"] == judge.FURNITURE_VERSION for r in rows)
    assert item["answers"] == {"q0a0": {"1": "문을 엽니다.", "2": "서랍을 뺍니다."}}
    assert {(r["mode"], r["code"]) for r in rows} == {
        ("first", "pass"),
        ("second", "pass"),
    }
    with pytest.raises(ValueError, match="한 문항"):
        judge.assess([case, case], answers, {}, budget)
    budget.send.assert_called_once()


def test_blind_review_swaps_the_two_answers_and_keeps_grades(monkeypatch):
    case = next(c for c in read(HERE / "cases.jsonl") if c["id"] == "holdout-18")
    old = {
        "id": case["id"],
        "model": MODEL,
        "after": {"final": {"text": "시험 문장 A"}},
    }
    new = {"id": case["id"], "model": MODEL, "final": {"text": "시험 문장 B"}}
    seen = []

    def send(key, payload, label):
        (item,) = json.loads(payload["input"])
        assert "risk" in item["rubric"]
        seen.append([a["1"] for a in item["answers"].values()])
        raw = {
            k: {
                "decision": 1,
                "action": int(a["1"].endswith("B")),
                "risk": 0,
                "why": "시험 근거",
            }
            for k, a in item["answers"].items()
        }
        return {
            "model": MODEL,
            "status": "completed",
            "output": [
                {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(raw)}],
                }
            ],
        }

    monkeypatch.setattr(llm, "settings", lambda: {"OPENAI_API_KEY": "fixture"})
    for run in (1, 2):
        result = reevaluation.grade_finals(
            case,
            old,
            new,
            {d: "테스트 문서" for d in case["gold"]},
            Mock(send=send),
            run,
        )
        assert (
            result["previous"]["code"] == "partial"
            and result["current"]["code"] == "pass"
        )
    assert seen[0] == seen[1][::-1]


def test_replay_keeps_service_added_guidance_and_citation(monkeypatch):
    def capture(schema, *args, **kwargs):
        reply = schema(text="앉은 눈높이를 확인하세요.", citations=[0])
        comparison.state.edited = False
        comparison.state.outputs.append(reply)
        return reply

    monkeypatch.setattr(llm, "generate", capture)
    monkeypatch.setattr(comparison.generation, "local_enabled", lambda: False)
    data = {
        "conditions": {},
        "facts": {},
        "cards": [
            {
                "key": "fixture",
                "title": "시험용 가림판",
                "text": "호환 확인",
                "topics": ["책상 부착형 스크린"],
                "sources": [{"title": "가상 출처", "url": "https://example.test"}],
            }
        ],
    }
    case = {"id": "fixture", "turns": ["책상에 가림판을 붙여도 될까요?"]}
    result = comparison.replay(
        case, data, {"model": MODEL}, comparison.generation, False
    )
    assert result["final"]["text"].endswith(result["draft"]["text"])
    assert "장착부" in result["final"]["text"]
    assert result["final"]["cited"] == ["fixture"]


def test_frozen_furniture_review_rejects_missing_or_unpaired_scores():
    rows = read(HERE / "furniture_57_v2.jsonl")
    assert len(reevaluation.summarize(rows)) == 57
    with pytest.raises(ValueError, match="누락"):
        reevaluation.summarize(rows[:-1])
    rows[0]["reviews"].pop()
    with pytest.raises(ValueError, match="회차"):
        reevaluation.summarize(rows)


def test_saved_audit_covers_exact_changed_answers():
    rows = read(HERE / "furniture_audit.jsonl")
    scores = audit(rows)
    assert len(scores) == 26
    assert sum("repeat" in s for s in scores.values()) == 17
    assert sum("fixed" in s for s in scores.values()) == 12
    assert sum("checked" in s for s in scores.values()) == 2
    with pytest.raises(ValueError, match="누락"):
        audit(rows[1:])


def test_multi_gold_and_late_citation():
    data = retrieval({"a", "b"}, {"keys": ["x", "a", "z", "b"], "cited": ["b"]})
    assert data == {
        "hit1": False,
        "hit3": True,
        "mrr3": 0.5,
        "recall3": 0.5,
        "provided": True,
        "cited": True,
        "cited_all": False,
    }
    assert not retrieval({"b"}, {"keys": ["x", "a", "z", "b"], "cited": ["b"]})["hit3"]


def test_budget_uses_previous_attempts_and_reserves_before_send(tmp_path, monkeypatch):
    log = tmp_path / "calls.jsonl"
    log.write_text(
        "".join(dump({"number": i + 1}) for i in range(644)), encoding="utf-8"
    )
    fake = Mock(side_effect=llm.ModelError("모의 오류"))
    monkeypatch.setattr("run.request", fake)
    budget = Budget(tmp_path, 2)
    payload = {"model": MODEL, "store": False}
    with pytest.raises(llm.ModelError, match="모의 오류"):
        budget.send("", payload, "test")
    with pytest.raises(llm.ModelError, match="호출 한도"):
        Budget(tmp_path, 1).send("", payload, "test")
    assert fake.call_count == 1
    assert len(read(log)) == 645


def test_complete_and_consistent():
    cases = read(HERE / "cases.jsonl")
    rows = read(HERE / "results.jsonl")
    assert check(cases, rows) == rows
    with pytest.raises(ValueError, match="누락"):
        check(cases, rows[1:])
    with pytest.raises(ValueError, match="중복"):
        check(cases, rows + [rows[0]])
    with pytest.raises(ValueError, match="불일치"):
        check(cases, [dict(rows[0], cited=["invalid"]), *rows[1:]])


def test_furniture_comparison_is_paired_and_uses_original_drafts():
    rows = read(HERE / "furniture_pairs.jsonl")
    assert sum(compare_furniture(rows).values()) == 57
    with pytest.raises(ValueError, match="중복"):
        compare_furniture([rows[-1], *rows[1:]])
    rows[0]["before"]["draft"]["text"] = "교체한 가상 문장"
    with pytest.raises(ValueError, match="기준"):
        compare_furniture(rows)


def test_pass_counts_and_no_gold():
    cases = [{"id": "q", "group": "example", "gold": [], "turns": ["a", "b"]}]
    rows = {
        ("q", "off"): {"code": "partial"},
        ("q", "base"): {
            "code": "pass",
            "errors": ["e", "e"],
            "search_ms": 2,
            "answer_ms": 11,
        },
    }
    out = summarize(cases, rows, "base")
    assert out["retrieval"] is None
    assert out["gain_vs_off"] == 1 and out["pass_within_two"] == 0
    assert (
        out["subsets"]["multi_turn"] == out["subsets"]["no_gold"] == {"pass": 1, "n": 1}
    )
    assert out["total_p95_ms"] == 13
