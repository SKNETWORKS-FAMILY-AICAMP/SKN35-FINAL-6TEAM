import argparse

import pytest

from tests.rag_agent.evaluation.metrics import load_cases, score, summarize
from tests.rag_agent.evaluation.report import write_report
from tests.rag_agent.evaluation.run import TESTS, replay, report_root


@pytest.mark.parametrize(("domain", "normal", "exception"), [("pc", 146, 9), ("interior", 25, 0)])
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


def test_compound_requires_every_key_by_rank_five():
    c = {"kind": "복합 근거", "type": "normal", "gold": ["a", "b"]}
    assert score(c, ["a", "a", "x", "b"], {"a", "b"})["rank"] == 4
    assert score(c, list("axxxxb"), {"a", "b"})["status"] == "Fail"
    assert score(c, ["a"], {"a"})["status"] == "Blocked"
    assert score(c | {"kind": "대체 근거"}, ["b"], {"b"})["rank"] == 1


@pytest.mark.parametrize("route", ["seller", "policy", "exact"])
def test_exception_routes(route):
    c = {"type": "exception", "route": route, "gold": []}
    assert score(c, [], set(), mode=route, calls=0)["status"] == "Pass"
    assert score(c, ["wrong"], set(), mode=route, calls=0)["status"] == "Fail"
    assert score(c, [], set(), mode="hybrid", calls=0)["status"] == "Fail"
    if route != "exact":
        assert score(c, [], set(), mode=route, calls=1)["status"] == "Fail"
        assert score(c, [], set(), mode=route)["status"] == "Blocked"
    assert summarize([score(c, [], set(), mode=route, calls=0)])["Hit@5"] is None


def test_previous_snapshot_still_readable():
    from tests.rag_agent.evaluation.metrics import DATA

    assert [len(load_cases(d, DATA / "1216")) for d in ("pc", "interior")] == [166, 27]


def test_citations_are_not_ranks(tmp_path):
    import json

    from tests.rag_agent.evaluation.deployed import save_deployed

    c = load_cases("pc")[0]
    row = {"answer": "답변", "sources": [{"title": "표시 출처"}], "ms": 125, "outcome": "답변 수신"}
    assert save_deployed(tmp_path, [c], {c["id"]: row}) == 0
    data = json.loads(next(tmp_path.glob("report-*/results.json")).read_bytes())
    assert data["cases"][0]["rank"] is None
    assert "Hit@5" not in data["summary"]["pc/response"]


def test_deployment_error_only_shows_known_messages():
    import httpx

    from tests.rag_agent.evaluation.deployed import error_detail

    msg = "현재 상담이 가득 찼습니다. 잠시 후 다시 시도해 주세요."
    assert error_detail(httpx.Response(503, json={"detail": msg})) == msg
    assert error_detail(httpx.Response(503, json={"detail": "internal data"})) == ""
    assert error_detail(httpx.Response(503, text="internal data")) == ""


@pytest.mark.parametrize("stage", ["상담 시작", "질문 전송", "timeout"])
def test_failed_consultation_timing(stage, monkeypatch):
    from types import SimpleNamespace

    import httpx

    from tests.rag_agent.evaluation import deployed

    msg = "생성 답변이나 인용 근거를 확인하지 못했습니다. 다시 질문해 주세요."

    def respond(req):
        if req.url.path.endswith("/sessions") and stage != "상담 시작":
            return httpx.Response(200, json={"session_id": "demo"})
        if stage == "timeout":
            raise httpx.ReadTimeout("internal", request=req)
        return httpx.Response(503, json={"detail": msg})

    timing = {}
    ticks = iter([1, 2, 3, 3.25])
    monkeypatch.setattr(deployed, "time", SimpleNamespace(perf_counter=lambda: next(ticks)))
    with (
        httpx.Client(base_url=deployed.URL, transport=httpx.MockTransport(respond)) as client,
        pytest.raises(httpx.HTTPError) as exc,
    ):
        deployed.call(client, {"domain": "pc", "question": "문의"}, timing)
    info = deployed.record_failure(exc.value, timing)
    assert info["step"] == ("상담 시작" if stage == "상담 시작" else "질문 전송")
    assert info["ms"] == (1000 if stage == "상담 시작" else 250)
    assert info.get("http") == (None if stage == "timeout" else 503)
    assert info["detail"] == ("요청 제한 시간 초과" if stage == "timeout" else msg)
