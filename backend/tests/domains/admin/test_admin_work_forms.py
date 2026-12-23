from admin_work_fixtures import add_quote, build_quote_check

from app.admin.work import audit, forms, tools


def test_correct_form_passes(db):
    run_id, request, response = build_quote_check(db)
    assert response["fields"]["matched"]["value"] is True
    assert forms.check(db, run_id, "QUOTE_CHECK", request, response) == []


def test_changed_value_is_rejected(db):
    run_id, request, response = build_quote_check(db)
    response["fields"]["items_total"]["value"] = 1
    assert forms.check(db, run_id, "QUOTE_CHECK", request, response)


def test_missing_field_wrong_request_and_foreign_evidence_are_rejected(db):
    run_id, request, response = build_quote_check(db)
    other_run, _ = audit.open_run(db, "S1", "EVENT", "quote:other")
    assert forms.check(db, other_run, "QUOTE_CHECK", request, response)  # 다른 실행의 근거
    assert forms.check(db, run_id, "QUOTE_CHECK", {"quote_id": 999}, response)
    del response["fields"]["matched"]
    assert forms.check(db, run_id, "QUOTE_CHECK", request, response)


def test_evidence_for_another_quote_is_rejected(db):
    run_id, _, response = build_quote_check(db)
    other = {"quote_id": add_quote(db, [(101, 1, 1000)])}
    response["request"] = other
    assert forms.check(db, run_id, "QUOTE_CHECK", other, response)


def test_missing_quote_is_saved_as_failed_tool_run(db):
    run_id, _ = audit.open_run(db, "S1", "EVENT", "quote:9")
    snapshot = tools.run_tool(db, run_id, "read_quote", {"quote_id": 9})
    assert snapshot.ok is False
    saved = db.execute(
        "SELECT ok FROM admin_tool_runs WHERE tool_run_id = ?", (snapshot.tool_run_id,)
    ).fetchone()
    assert saved[0] == 0


def test_unregistered_part_has_no_stock_numbers(db):
    run_id, _ = audit.open_run(db, "S1", "EVENT", "quote:u")
    snapshot = tools.run_tool(db, run_id, "read_stock", {"part_ids": [555]})
    request = {"source_ref": "quote:u", "quantities": {555: 1}}
    response = forms.build("STOCK_CHANGE", request, {"read_stock": snapshot})
    assert response["fields"]["changes"]["value"] == [
        {"part_id": 555, "delta": -1, "before": None, "after": None}
    ]
    assert forms.check(db, run_id, "STOCK_CHANGE", request, response) == []
