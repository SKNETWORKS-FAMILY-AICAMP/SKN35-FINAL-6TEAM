import argparse

import pytest

from tests.rag_agent.evaluation.metrics import load_cases, score, summarize
from tests.rag_agent.evaluation.report import write_report
from tests.rag_agent.evaluation.run import TESTS, replay, report_root


@pytest.mark.parametrize(("domain", "normal", "exception"), [("pc", 144, 22), ("interior", 23, 4)])
def test_sheet_snapshot(domain, normal, exception):
    cases = load_cases(domain)
    assert sum(c["type"] == "normal" for c in cases) == normal
    assert sum(c["type"] == "exception" for c in cases) == exception


def test_first_match_and_cutoff():
    case = {"type": "normal", "gold": ["a", "b"]}
    result = score(case, ["x", "b", "b", "a"], {"b"})
    assert result["rank"] == 2 and result["rr5"] == 0.5
    assert result["hit1"] == 0 and result["hit3"] == 1
    assert score(case, list("1234a"), {"a"})["hit5"] == 1
    assert score(case, list("12345a"), {"a"})["status"] == "Fail"


def test_report_denominator(tmp_path):
    case = load_cases("pc")[0]
    gold = case["gold"][0]
    exception = next(r for r in load_cases("pc") if r["type"] == "exception")
    items = [
        score(case, [gold], {gold}),
        score(case, [], {gold}),
        score(case, [], set()),
        score(case, [], {gold}, "검색 오류"),
        score(exception, [gold], {gold}),
    ]
    assert [r["status"] for r in items] == ["Pass", "Fail", "Blocked", "Blocked", "N/T"]
    assert summarize(items)["Hit@5"] == 0.5
    assert summarize(items[2:])["MRR@5"] is None
    rows = [
        case | item | {"ms": 1, "mode": "keyword", "id": str(i)} for i, item in enumerate(items[:4])
    ]
    folder = tmp_path / "report"
    write_report(folder, rows, {"pc/normal": summarize(rows)})
    assert {p.suffix for p in folder.iterdir()} == {".json", ".xlsx", ".xml"}


def test_replay_recomputes_first_rank_without_querying():
    case = load_cases("pc")[0]
    old = case | {
        "mode": "keyword",
        "ms": 5,
        "top5": ["other", case["gold"][0]],
        "status": "Fail",
        "rank": None,
    }
    history = {case["id"]: old}
    row = replay(case, history)
    assert (row["rank"], row["status"], row["mode"]) == (2, "Pass", "replay/keyword")
    assert replay(case, {})["hit5"] is None
    assert replay(case | {"question": "변경"}, history)["status"] == "Blocked"
    assert replay(case | {"gold": ["changed"]}, history)["status"] == "Blocked"
    old.update(status="Blocked", reason="검색 대상에 기대 문단 없음", top5=[])
    assert replay(case, history)["status"] == "Blocked"


def test_only_write_under_tests():
    assert report_root(TESTS / "reports") == TESTS / "reports"
    with pytest.raises(argparse.ArgumentTypeError):
        report_root(TESTS / ".." / "app")
