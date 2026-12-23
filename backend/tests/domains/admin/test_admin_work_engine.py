import pytest
from admin_work_fixtures import build_quote_check, requests_of, run_status

from app.admin.work import audit, engine, forms, tools


def fresh_form(db, run_id, request):
    snapshot = tools.run_tool(db, run_id, "read_quote", {"quote_id": request["quote_id"]})
    return forms.build("QUOTE_CHECK", request, {"read_quote": snapshot})


def test_bad_then_good_passes_on_second_attempt(db):
    run_id, request, _ = build_quote_check(db)
    spoil = iter([True, False])
    sent = []

    def handler():
        reply = fresh_form(db, run_id, request)
        if next(spoil):
            reply["fields"]["items_total"]["value"] = 1
        sent.append(reply)
        return reply

    assert engine.ask(db, run_id, "판매", "QUOTE_CHECK", request, handler) == sent[-1]
    assert [r["status"] for r in requests_of(db, run_id)] == ["REJECTED", "OK"]
    reviews = [s for s in audit.steps(db, run_id) if s["role"] == "센터장"]
    assert [s["status"] for s in reviews] == [
        "OK"
    ]  # 코드 검사에 걸린 시도는 센터장에게 가지 않는다
    assert run_status(db, run_id) == "RUNNING"


def test_two_failures_escalate(db):
    run_id, request, _ = build_quote_check(db)

    def broken():
        raise RuntimeError("조회 실패")

    with pytest.raises(engine.Escalated, match="조회 실패"):
        engine.ask(db, run_id, "판매", "QUOTE_CHECK", request, broken)
    assert run_status(db, run_id) == "ESCALATED"
    assert [r["status"] for r in requests_of(db, run_id)] == ["ERROR", "ERROR"]


def test_review_can_reject_a_form_that_passes_code_check(db):
    run_id, request, _ = build_quote_check(db)
    with pytest.raises(engine.Escalated, match="누락"):
        engine.ask(
            db,
            run_id,
            "판매",
            "QUOTE_CHECK",
            request,
            lambda: fresh_form(db, run_id, request),
            review=lambda response: ["누락"],
        )
    assert [r["status"] for r in requests_of(db, run_id)] == ["REJECTED", "REJECTED"]


def test_evidence_queried_before_the_request_is_rejected(db):
    run_id, request, old = build_quote_check(db)
    with pytest.raises(engine.Escalated, match="이전 조회"):
        engine.ask(db, run_id, "판매", "QUOTE_CHECK", request, lambda: old)
