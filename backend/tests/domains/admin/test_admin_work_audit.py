import pytest

from app.admin.work import audit


def test_same_source_opens_one_run(db):
    first = audit.open_run(db, "S1", "EVENT", "quote:1")
    assert first[1] is True
    assert audit.open_run(db, "S1", "EVENT", "quote:1") == (first[0], False)


def test_steps_are_numbered_and_versioned(db):
    run_id, _ = audit.open_run(db, "S1", "EVENT", "quote:1")
    audit.add_step(db, run_id, "경영", "DRAFT", "OK", reason="계획")
    audit.add_step(db, run_id, "센터장", "REVIEW", "OK")
    found = audit.steps(db, run_id)
    assert [s["seq"] for s in found] == [1, 2]
    assert found[0]["rule_version"] == "work-v1" and found[0]["model_version"] is None


def test_unknown_status_is_refused(db):
    run_id, _ = audit.open_run(db, "S1", "EVENT", "quote:1")
    with pytest.raises(ValueError):
        audit.set_status(db, run_id, "DONE")
