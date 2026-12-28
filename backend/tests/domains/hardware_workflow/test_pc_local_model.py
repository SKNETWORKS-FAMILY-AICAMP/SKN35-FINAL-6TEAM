"""Offline integration tests using synthetic worker outputs and the fixture catalog."""

import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.api.pc_sessions import COOKIE
from app.consultation import llm, runpod
from app.domains.hardware.pc_consultation import (
    advisor,
    conditions,
    designer,
    flow,
    intent,
    quote_answers,
    service,
)
from app.domains.hardware.pc_consultation.catalog import CATEGORY_ORDER
from app.domains.hardware.pc_consultation.designer import generate
from app.domains.interior.consultation import generation
from app.main import create_app

RUN = "v4/test-run"


def test_guide_requires_an_unambiguous_verified_source():
    guide = next(
        d for d in advisor._guides().values() if d["metadata"].get("runtime") == "DirectML"
    )
    source = dict(chunk_key=guide["chunk_key"], text=guide["chunk_text"], url=guide["source_url"])
    q = "DirectML 공식 문서에서 요구하는 그래픽 API 버전이 뭔가요?"
    assert advisor._focused_guide(q, [source])
    assert not advisor._focused_guide(q, [source, source])
    assert not advisor._focused_guide(q, [source | {"text": "다른 문장"}])
    assert not advisor._focused_guide(q, [source | {"url": "https://example.com/"}])
    assert not advisor._focused_guide("GPU 두 개의 버전 비교", [source])
    assert not advisor._focused_guide("DirectML 카드 가격과 버전 알려줘", [source])
    assert not advisor._guide_score(q, guide | {"verification_status": "unverified"})
    assert not advisor._guide_score(
        q, guide | {"metadata": {"runtime": "DirectML", "model": "XYZ9000"}}
    )


def test_guide_restores_omitted_version_without_external_lookup(monkeypatch):
    guide = next(
        d for d in advisor._guides().values() if d["metadata"].get("runtime") == "DirectML"
    )
    source = dict(
        chunk_key=guide["chunk_key"],
        text=guide["chunk_text"],
        url=guide["source_url"],
        title=guide["source_title"],
        origin="배포 문단",
    )
    monkeypatch.setattr(advisor, "_retrieve", lambda *_: ("hybrid", [source]))
    monkeypatch.setattr(advisor, "provider_key", lambda: None)
    monkeypatch.setattr(
        advisor, "request_model", lambda *_: {"id": "resp_test", "model": "example"}
    )

    def parse(*_):
        return advisor._Reply(
            text="공식 자료에서 확인해 보세요.",
            intent="chat",
            amount=None,
            grounding="insufficient",
            citations=[],
        ), []

    monkeypatch.setattr(advisor, "_parse_reply", parse)
    answer = advisor.advise("DirectML 공식 문서의 필수 그래픽 API 버전은?", {"_hint": None}, [])
    assert "DirectX 12" in answer["text"] and answer["sources"] == [source]


def prediction(label, **fields):
    return dict(
        model=RUN, intent=label, ask=fields.get("ask"), query="", plan=dict(intent=label, **fields)
    )


@pytest.fixture
def serverless(monkeypatch):
    for name, value in {
        "BUILDWISE_RUNPOD_ENDPOINT_ID": "fixture-endpoint",
        "BUILDWISE_RUNPOD_INFERENCE_KEY": "fixture-inference",
        "BUILDWISE_PC_PROVIDER": intent.LOCAL,
        "BUILDWISE_PC_EXPECTED_RUN": "v5/pc-v5",
        "BUILDWISE_PC_REPLY_RUN": "",
        "BUILDWISE_INTERIOR_GENERATOR": "local-base",
        "BUILDWISE_INTERIOR_MODEL": "Qwen3.5-9B",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(intent, "HTTPConnection", Mock(side_effect=AssertionError))
    monkeypatch.setattr(generation, "HTTPConnection", Mock(side_effect=AssertionError))
    monkeypatch.setattr(llm, "request_openai", Mock(side_effect=AssertionError))
    connection = Mock()
    monkeypatch.setattr(runpod, "HTTPSConnection", connection)
    response = connection.return_value.getresponse.return_value
    response.status = 200
    return connection, response


def test_serverless_routes_pc_and_furniture_and_masks_contacts(serverless):
    connection, response = serverless

    def complete(target, body):
        output = {"target": target, "body": json.dumps(body)}
        response.read.return_value = json.dumps({"status": "COMPLETED", "output": output}).encode()

    plan = prediction("build") | {"model": "v5/pc-v5"}
    complete("pc", {"text": json.dumps(plan)})
    assert intent.predict("가상 상담 fixture@example.test", []).intent == "build"
    connection.assert_called_once_with("api.runpod.ai", timeout=270)
    method, path, raw, headers = connection.return_value.request.call_args.args
    assert method == "POST" and path == "/v2/fixture-endpoint/run"
    assert headers["Authorization"] == "Bearer fixture-inference"
    assert b"fixture-inference" not in raw
    request = json.loads(raw)
    assert request["input"] == {"target": "pc", "payload": {"turns": ["가상 상담 [이메일]"]}}
    assert request["policy"] == {"executionTimeout": 180000, "ttl": 450000}

    complete("pc", {"text": json.dumps({"model": "v5/pc-v5", "text": "{}"})})
    assert intent.generate({"input": "{}", "instructions": "", "text": {"format": {"schema": {}}}})
    assert (
        json.loads(connection.return_value.request.call_args.args[2])["input"]["payload"]["task"]
        == "structured"
    )

    message = {"role": "assistant", "content": json.dumps({"text": "가상 상담", "citations": []})}
    choice = {"finish_reason": "stop", "message": message}
    complete("interior", {"model": "Qwen3.5-9B", "choices": [choice]})
    assert generation.compose("배치 상담", [], {}, [], facts={}, seller_sources=[]) == (
        "가상 상담",
        [],
    )
    job = json.loads(connection.return_value.request.call_args.args[2])["input"]
    assert job["target"] == "interior" and job["payload"]["model"] == "Qwen3.5-9B"


@pytest.mark.parametrize("target", ["pc", "interior"])
def test_serverless_late_start_leaves_time_to_report_result(serverless, target, monkeypatch):
    connection, response = serverless
    now = 0

    def advance(seconds):
        nonlocal now
        now += seconds

    def result(_limit):
        status = "IN_QUEUE" if now < 235 else "IN_PROGRESS" if now < 252 else "COMPLETED"
        job = {"id": "fixture-job", "status": status}
        if status == "COMPLETED":
            job["output"] = {"target": target, "body": "{}"}
        return json.dumps(job).encode()

    monkeypatch.setattr(runpod, "monotonic", lambda: now)
    monkeypatch.setattr(runpod, "sleep", advance)
    response.read.side_effect = result
    assert runpod.infer(target, {}, limit=2) == b"{}"
    submit, *polls = connection.return_value.request.call_args_list
    method, path, raw, headers = submit.args
    assert (method, path) == ("POST", "/v2/fixture-endpoint/run")
    assert polls and 252 <= now < 260
    for poll in polls:
        assert poll.args == ("GET", "/v2/fixture-endpoint/status/fixture-job", None, headers)
    wait = runpod.WAIT_MS
    policy = json.loads(raw)["policy"]
    assert 235_000 + 17_000 < wait == 260_000
    assert wait < connection.call_args_list[0].kwargs["timeout"] * 1000 < 300_000
    assert policy["ttl"] >= wait + policy["executionTimeout"] + 10_000


def test_serverless_first_pc_plan_survives_transient_errors(
    serverless, monkeypatch, catalog_snapshot
):
    connection, response = serverless
    monkeypatch.setattr(runpod, "sleep", lambda _: None)
    survey = dict(
        mode="new",
        budget=1_500_000,
        purposes=["other"],
        resolution="fhd",
        frameRate="60",
        workScale="basic",
        problems=[],
        problemNote="",
        owned={},
    )
    fixture = designer.generate(designer.Design, "", {"survey": survey})
    monkeypatch.setattr(designer, "generate", generate)
    monkeypatch.setattr(service, "_read", lambda **_: catalog_snapshot)
    connection.return_value.connect.side_effect = [ConnectionRefusedError, None]
    busy = Mock(status=503)
    connection.return_value.getresponse.side_effect = [
        response,
        TimeoutError("private"),
        busy,
        response,
        response,
    ]
    result = {"model": "v5/pc-v5", "text": fixture.model_dump_json()}
    output = {"target": "pc", "body": json.dumps({"text": json.dumps(result)})}
    response.read.side_effect = [
        b'{"id":"fixture-job","status":"IN_QUEUE"}',
        b'{"id":"fixture-job","status":"IN_PROGRESS"}',
        json.dumps({"id": "fixture-job", "status": "COMPLETED", "output": output}).encode(),
    ]
    client = TestClient(create_app())
    root = "/api/pc-consult/sessions"
    session = client.post(root).json()["session_id"]
    plan = client.post(f"{root}/{session}/plan", json={"survey": survey})
    assert plan.status_code == 200 and plan.json()["steps"] == list(CATEGORY_ORDER)
    calls = connection.return_value.request.call_args_list
    assert [c.args[0] for c in calls] == ["POST", "GET", "GET", "GET", "GET"]
    assert connection.return_value.close.call_count == 6


def test_serverless_stops_after_repeated_status_errors(serverless, monkeypatch, caplog):
    connection, response = serverless
    monkeypatch.setattr(runpod, "sleep", lambda _: None)
    response.read.return_value = b'{"id":"fixture-job","status":"IN_QUEUE"}'
    connection.return_value.getresponse.side_effect = [response] + [Mock(status=503)] * 4
    with pytest.raises(llm.ModelError, match="GPU 상담 모델"):
        runpod.infer("pc", {}, limit=2)
    calls = connection.return_value.request.call_args_list
    assert [c.args[0] for c in calls] == ["POST", "GET", "GET", "GET", "GET"]
    assert "phase=poll http=503" in caplog.text


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "../other", "status": "IN_QUEUE"},
        {"id": "other", "status": "COMPLETED", "output": {"target": "pc", "body": "{}"}},
        {"id": "fixture-job", "status": "FAILED", "error": "private"},
        {"id": "fixture-job", "status": "TIMED_OUT"},
        {"id": "fixture-job", "status": "CANCELLED"},
    ],
)
def test_serverless_rejects_invalid_or_terminal_job(serverless, monkeypatch, caplog, bad):
    connection, response = serverless
    monkeypatch.setattr(runpod, "sleep", lambda _: None)
    queued = b'{"id":"fixture-job","status":"IN_QUEUE"}'
    invalid_id = bad["id"] == "../other"
    response.read.side_effect = ([] if invalid_id else [queued]) + [json.dumps(bad).encode()]
    with pytest.raises(llm.ModelError, match="GPU 상담 모델"):
        runpod.infer("pc", {"turns": ["private"]}, limit=2)
    assert [c.args[0] for c in connection.return_value.request.call_args_list] == (
        ["POST"] if invalid_id else ["POST", "GET"]
    )
    assert "elapsed_ms=" in caplog.text and "http=200" in caplog.text
    assert "private" not in caplog.text and "fixture-inference" not in caplog.text


def test_serverless_polling_stops_at_deadline(serverless, monkeypatch, caplog):
    connection, response = serverless
    now = 0

    def advance(seconds):
        nonlocal now
        assert 0 < seconds <= 2
        now += seconds
        assert now <= 260

    monkeypatch.setattr(runpod, "monotonic", lambda: now)
    monkeypatch.setattr(runpod, "sleep", advance)
    response.read.return_value = b'{"id":"fixture-job","status":"IN_QUEUE"}'
    with pytest.raises(llm.ModelError, match="GPU 상담 모델"):
        runpod.infer("interior", {}, limit=2)
    assert now == 260
    assert sum(c.args[0] == "POST" for c in connection.return_value.request.call_args_list) == 1
    assert "IN_QUEUE" in caplog.text and "TimeoutError" in caplog.text


def test_serverless_v12_only_writes_consultation_text(serverless, monkeypatch):
    connection, response = serverless
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", intent.REPLY_V12)
    document = {
        "chunk_key": "fixture",
        "origin": "가상 제조사",
        "title": "가상 근거",
        "text": "DDR5 지원",
    }
    monkeypatch.setattr(advisor, "_retrieve", lambda *_: ("exact", [document]))

    def complete(model, value):
        body = {"text": json.dumps({"model": model, "text": json.dumps(value)})}
        output = {"target": "pc", "body": json.dumps(body)}
        response.read.return_value = json.dumps({"status": "COMPLETED", "output": output}).encode()

    def submitted():
        return json.loads(connection.return_value.request.call_args.args[2])["input"]["payload"]

    answer = dict(
        text="DDR5를 지원해요.",
        grounding="documents",
        citations=["fixture"],
        intent="chat",
        amount=None,
    )
    complete(intent.REPLY_V12, answer)
    result = advisor.advise("어떤 메모리를 쓸 수 있나요?", {}, [])
    assert result["model"] == intent.REPLY_V12 and result["sources"] == [document]
    assert submitted()["reply_run"] == intent.REPLY_V12
    assert json.loads(submitted()["input"])["evidence"] == [document]
    complete(intent.REPLY_V12, {**answer, "citations": ["other-company"]})
    with pytest.raises(advisor.AdvisorError):
        advisor.advise("어떤 메모리를 쓸 수 있나요?", {}, [])
    complete("v5/pc-v5", answer)
    with pytest.raises(llm.ModelError):
        advisor.advise("어떤 메모리를 쓸 수 있나요?", {}, [])
    design = {
        "instructions": "",
        "input": "{}",
        "text": {"format": {"name": "Design", "schema": {}}},
    }
    complete("v5/pc-v5", {})
    assert intent.generate(design).model == "v5/pc-v5"
    assert "reply_run" not in submitted()
    complete(intent.REPLY_V12, {})
    with pytest.raises(llm.ModelError):
        intent.generate(design)


def test_v12_session_preserves_official_reference(serverless, monkeypatch, caplog):
    connection, response = serverless
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", intent.REPLY_V12)
    question = "ThinkPad T14 Gen 4 인텔 DDR4 모델 RAM 슬롯은 몇 개예요?"
    calls = []

    def complete(*_):
        payload = json.loads(connection.return_value.request.call_args.args[2])["input"]["payload"]
        calls.append(payload)
        if "turns" in payload:
            value = prediction("spec") | {"model": "v5/pc-v5"}
        elif "category" in payload["schema"]["properties"]:
            pref = dict(
                apply_recommended_build=False, category=None, requirement="", clarification=""
            )
            value = {"model": "v5/pc-v5", "text": json.dumps(pref)}
        else:
            data = json.loads(payload["input"])
            assert data["question"] == question
            (source,) = data["evidence"]
            assert "슬롯 1개" in source["text"]
            answer = dict(
                text="램 슬롯은 1개입니다.",
                intent="chat",
                grounding="documents",
                citations=[source["chunk_key"]],
                amount=None,
            )
            value = {"model": intent.REPLY_V12, "text": json.dumps(answer)}
        output = {"target": "pc", "body": json.dumps({"text": json.dumps(value)})}
        return json.dumps({"status": "COMPLETED", "output": output}).encode()

    response.read.side_effect = complete
    client = TestClient(create_app())
    root = "/api/pc-consult/sessions"
    session = client.post(root).json()["session_id"]
    with caplog.at_level("INFO", logger=intent.__name__):
        result = client.post(f"{root}/{session}/messages", json={"text": question})
    assert result.is_success, result.text
    assert [r.getMessage() for r in caplog.records if r.name == intent.__name__] == [
        f"PC 상담 본문 수신 model={intent.REPLY_V12}"
    ]
    assert calls[0]["turns"] == [question]
    assert [p.get("reply_run") for p in calls] == [None, None, intent.REPLY_V12]
    body = result.json()
    assert body["text"] == "램 슬롯은 1개입니다."
    assert "Gen_4_Intel" in body["sources"][0]["url"]
    assert body["messages"][-1]["sources"] == body["sources"]


def test_v12_deployed_questions_need_no_gpu(serverless, monkeypatch):
    connection, _ = serverless
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", intent.REPLY_V12)
    connection.side_effect = AssertionError("검증된 답변에 GPU를 호출했습니다.")
    client = TestClient(create_app())
    root = "/api/pc-consult/sessions"

    def ask(text):
        session = client.post(root).json()["session_id"]
        result = client.post(f"{root}/{session}/messages", json={"text": text})
        assert result.is_success, result.text
        data = result.json()
        assert data["action"] is None and data["messages"][-1]["sources"] == data["sources"]
        return data

    spec = ask("ThinkPad T14 Gen 4 인텔 모델 RAM 슬롯은 몇 개예요?")
    assert all(term in spec["text"] for term in ("DDR4", "DDR5", "SO-DIMM", "1개", "LPDDR5x", "없"))
    assert "Gen_4_Intel" in spec["sources"][0]["url"]
    budget = ask(
        "게임용 조립 PC 본체 예산은 200만 원이고 QHD에서 배틀그라운드를 해요. "
        "그래픽카드에 90만 원을 쓰면 다른 부품에는 얼마를 쓸 수 있나요?"
    )
    assert "1,100,000원" in budget["text"] and not budget["sources"]
    connection.assert_not_called()


@pytest.mark.parametrize(
    "text",
    [
        "메모리 슬롯은 1개이고 SO-DIMM은 사용不能해요.",
        "이 모델은 SO-DIMM을 사용할 수 없어요.",
        "램 슬롯은 총 두 개예요.",
        "이 구성에서 최대 128GB를 사용할 수 있어요.",
        "슬롯은 1개입니다. <|im_end|>",
        "DDR4 램 슬롯이 3개이고 최대 128GB입니다.",
        "슬롯은 1개입니다. 슬롯은 1개입니다. 슬롯은 1개입니다.",
    ],
)
def test_v12_bad_slot_claim_uses_verified_source(serverless, monkeypatch, text):
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", intent.REPLY_V12)
    question = "ThinkPad T14 Gen 4 인텔 DDR4 모델 RAM 슬롯은 몇 개예요?"
    (doc,) = advisor.official_references.retrieve(question)
    answer = dict(
        text=text, intent="chat", grounding="documents", amount=None, citations=[doc["chunk_key"]]
    )
    monkeypatch.setattr(
        advisor,
        "request_model",
        lambda *_: intent.Generation(model=intent.REPLY_V12, text=json.dumps(answer)),
    )
    result = advisor.advise(question, {}, [])
    assert result["text"] != text and "1개" in result["text"] and "SO-DIMM" in result["text"]
    assert result["sources"] == [doc] and result["intent"] == "chat"


def test_v12_rejects_uncited_slot_count_and_keeps_generations_separate(serverless, monkeypatch):
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", intent.REPLY_V12)
    question = "ThinkPad T14 Gen 5 Intel 모델 RAM 슬롯은 몇 개예요?"
    answer = dict(
        text="슬롯은 1개예요.", intent="chat", grounding="catalog", amount=None, citations=[]
    )
    monkeypatch.setattr(
        advisor,
        "request_model",
        lambda *_: intent.Generation(model=intent.REPLY_V12, text=json.dumps(answer)),
    )
    result = advisor.advise(question, {}, [])
    assert "슬롯 2개" in result["text"] and "Gen_5_Intel" in result["sources"][0]["url"]
    assert (
        advisor.official_references.verified_answer("ThinkPad T14 Gen 3 인텔 RAM 슬롯은?") is None
    )


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("전체 예산 2,000,000원 GPU에 90만 원을 쓰면 얼마나 남나요?", "1,100,000원"),
        ("본체 예산 이백만 원, 글카에 구십만 원 쓰면 얼마 남아?", "1,100,000원"),
        ("본체 예산 200만, GPU에 90만원 CPU에 30만원 쓰면 얼마 남나요?", "800,000원"),
        ("총예산 200만 원에서 프로세서에 25.5만원 배정하면 얼마 남죠?", "1,745,000원"),
        ("총예산 200만원, GPU 200만원이면 나머지는 얼마야?", "금액은 0원"),
        ("예산 200만 원에 GPU에 250만원 쓰면 얼마 남아?", "500,000원 초과"),
        ("그래픽카드에 90만 원 쓰면 얼마 남아요?", "전체 예산을 알려"),
    ],
)
def test_v12_allocation_is_read_only(serverless, monkeypatch, question, expected):
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", intent.REPLY_V12)
    connection, _ = serverless
    reply = service.chat(question, None, {}, [])
    assert expected in reply["text"] and set(reply) == {"text", "sources"}
    connection.assert_not_called()


def test_v12_scenario_is_separate_from_confirmed_budget(serverless, monkeypatch):
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", intent.REPLY_V12)
    question = "본체 예산은 200만 원이고 GPU에 90만원을 쓰면 얼마 남아요?"
    plan = quote_answers.budget_plan(question, [], None)
    assert plan == {
        "total_krw": 2_000_000,
        "hypothetical_gpu_krw": 900_000,
        "other_parts_krw": 1_100_000,
    }
    history = [
        {"role": "user", "content": "총예산 150만 원, GPU 예산 50만 원으로 확정"},
        {"role": "assistant", "content": "총예산은 500만 원입니다."},
    ]
    followup = "그래픽카드 예산을 65만원으로 바꾸면 얼마가 남나요?"
    assert "850,000원" in service.chat(followup, None, {}, history)["text"]
    assert quote_answers.budget_plan(followup, history, None)["confirmed_gpu_krw"] == 500_000


@pytest.mark.parametrize(
    "question",
    [
        "GPU에 90만원 더 쓰면 얼마 남아?",
        "GPU에 90만원 또는 70만원 쓰면 얼마 남아?",
        "GPU 90만원 혹은 CPU 50만원을 쓰면 얼마가 남아?",
        "GPU에 -90만원을 쓰면 얼마 남아?",
        "남은 예산은 90만원인데 GPU에 40만원 쓰면 얼마 남아?",
        "GPU에 90만원 쓰면 남는 돈으로 CPU도 추천해 줘",
        "GPU를 90만원으로 바꿔 줘. 얼마 남아?",
    ],
)
def test_v12_ambiguous_amounts_and_actions_are_not_allocations(question):
    assert quote_answers.budget_question(question, 2_000_000, [], has_selection=False) is None


@pytest.mark.parametrize("bad_text", ["", "잘린 JSON", '{"text":"미완성"}'])
def test_v12_malformed_answer_keeps_state_but_wrong_worker_is_an_error(
    serverless, monkeypatch, bad_text
):
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", intent.REPLY_V12)
    monkeypatch.setattr(intent, "predict", lambda *a, **kw: None)
    monkeypatch.setattr(designer, "enabled", lambda: False)
    monkeypatch.setattr(advisor, "_retrieve", lambda *_: ("none", []))
    monkeypatch.setattr(
        intent,
        "_worker",
        lambda *a, **kw: json.dumps({"model": intent.REPLY_V12, "text": bad_text}),
    )
    prior = {"budget_krw": 2_000_000}
    result = service.chat("어떤 점을 고려해야 할까요?", None, {}, [], previous=prior)
    assert result["sources"] == [] and "알려 주세요" in result["text"]
    assert set(result) == {"text", "sources"} and prior == {"budget_krw": 2_000_000}
    monkeypatch.setattr(
        intent, "_worker", lambda *a, **kw: json.dumps({"model": "v5/pc-v5", "text": bad_text})
    )
    with pytest.raises(llm.ModelError, match="버전"):
        service.chat("어떤 점을 고려해야 할까요?", None, {}, [], previous=prior)


def test_serverless_rejects_unknown_writer_before_sending(serverless, monkeypatch):
    connection, _ = serverless
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", "v12/other")
    with pytest.raises(llm.ModelError):
        intent.generate(
            {
                "instructions": "",
                "input": "{}",
                "text": {"format": {"name": "consultation_reply", "schema": {}}},
            }
        )
    connection.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    ["timeout", "disconnect", "unavailable", "redirect", "oversize", "wrong", "queued", "failed"],
)
def test_serverless_never_resubmits_an_uncertain_job(serverless, failure, caplog):
    connection, response = serverless
    if failure == "timeout":
        connection.return_value.request.side_effect = TimeoutError
    elif failure == "disconnect":
        connection.return_value.getresponse.side_effect = ConnectionResetError("private")
    elif failure == "unavailable":
        response.status = 503
    elif failure == "redirect":
        response.status = 307
    elif failure == "oversize":
        response.read.return_value = b" " * 512001
    else:
        status = {"wrong": "COMPLETED", "queued": "IN_QUEUE", "failed": "FAILED"}[failure]
        response.read.return_value = json.dumps(
            {"status": status, "output": {"target": "interior", "body": "private"}}
        ).encode()
    with pytest.raises(llm.ModelError) as error:
        intent.predict("가상 상담", [])
    assert "private" not in str(error.value) and "private" not in caplog.text
    assert "phase=submit" in caplog.text or "phase=output" in caplog.text
    connection.return_value.request.assert_called_once()
    connection.return_value.close.assert_called_once()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("BUILDWISE_RUNPOD_ENDPOINT_ID", "../other"),
        ("BUILDWISE_RUNPOD_INFERENCE_KEY", ""),
        ("BUILDWISE_INTERIOR_MODEL", "Qwen3.5-4B"),
        ("BUILDWISE_PC_EXPECTED_RUN", "v4/test"),
    ],
)
def test_serverless_rejects_invalid_configuration_before_sending(
    serverless, monkeypatch, name, value
):
    connection, _ = serverless
    monkeypatch.setenv(name, value)
    with pytest.raises(llm.ModelError):
        intent.predict("가상 상담", [])
    connection.assert_not_called()


@pytest.fixture
def local(monkeypatch, request):
    run = getattr(request, "param", RUN)
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", intent.LOCAL)
    monkeypatch.setenv("BUILDWISE_PC_EXPECTED_RUN", run)
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", "")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(advisor, "_request_openai", lambda *_: pytest.fail("external call"))
    monkeypatch.setattr(advisor, "_retrieve", lambda *_: ("keyword", []))
    assert designer.enabled() and advisor.provider_key() is None
    plans, requests = [], []

    def worker(data, **_):
        requests.append(data)
        if "turns" in data:
            return json.dumps(plans.pop(0))
        assert set(data) == {"task", "schema", "instructions", "input"}
        fields = data["schema"]["properties"]
        if "steps" in fields:
            result = dict(
                steps=[
                    dict(category=c, reason="테스트 설계", budget_weight=1, minimum_spec=None)
                    for c in CATEGORY_ORDER
                ],
                extra_requirements=[],
                requires_ssd=False,
                required_gpu_chipset=None,
                clarification="",
            )
        elif "category" in fields:
            result = dict(
                apply_recommended_build=False, category=None, requirement="", clarification=""
            )
        else:
            result = dict(
                text="테스트 상담 답변",
                intent="chat",
                amount=None,
                citations=[],
                grounding="clarification",
            )
        return json.dumps(dict(model=run, text=json.dumps(result)))

    monkeypatch.setattr(intent, "_worker", worker)
    return plans, requests


def test_pc_local_and_furniture_openai_in_same_process(local, monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.setenv("BUILDWISE_PC_PROVIDER", intent.LOCAL)
    monkeypatch.setenv("BUILDWISE_INTERIOR_GENERATOR", "")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    answer = {"type": "output_text", "text": json.dumps({"intent": "show_candidates"})}
    openai = Mock(
        return_value={
            "status": "completed",
            "output": [{"role": "assistant", "content": [answer]}],
        }
    )
    monkeypatch.setattr(generation.llm, "request_openai", openai)
    plans, requests = local
    plans.append(prediction("spec", items=["가상 칩셋"]))
    reply = service.chat("이 부품 특징은 뭐예요?", None, {}, [])
    assert reply["text"] == "테스트 상담 답변"
    assert advisor.provider() == intent.LOCAL and advisor.provider_key() is None
    assert "turns" in requests[0] and requests[1]["task"] == "structured"
    openai.assert_not_called()
    assert generation.recommendation_intent("책상 추천해 주세요", [], []) == "preview"
    openai.assert_called_once()


def test_pc_override_requires_worker_even_with_openai_enabled(monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.setenv("BUILDWISE_PC_PROVIDER", intent.LOCAL)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setattr(intent, "_worker", Mock(side_effect=TimeoutError))
    monkeypatch.setattr(advisor, "_request_openai", lambda *_: pytest.fail("external call"))
    with pytest.raises(advisor.AdvisorError, match="로컬 PC 의도"):
        service.chat("추천해 주세요", None, {}, [])


def test_pc_provider_override_and_legacy_default(monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", intent.LOCAL)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("BUILDWISE_PC_PROVIDER", "openai")
    assert not intent.enabled() and advisor.provider_key() == "fixture"
    monkeypatch.setenv("BUILDWISE_PC_PROVIDER", "")
    assert intent.enabled() and advisor.provider_key() is None
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.setenv("BUILDWISE_PC_PROVIDER", "invalid")
    assert not designer.enabled()
    with pytest.raises(advisor.AdvisorError):
        advisor.provider_key()


def test_local_conversation_design_and_revision(catalog_snapshot, local, monkeypatch):
    plans, requests = local
    monkeypatch.setattr(designer, "generate", generate)
    monkeypatch.setattr(service, "_read", lambda **kw: catalog_snapshot)
    app = create_app()
    client = TestClient(app)
    root = "/api/pc-consult/sessions"
    session_id = client.post(root).json()["session_id"]
    path = f"{root}/{session_id}"
    session = app.state.pc_sessions.read(session_id, client.cookies.get(COOKIE))

    def ask(question, label, **fields):
        plans.append(prediction(label, **fields))
        result = client.post(path + "/messages", json={"text": question})
        assert result.is_success, result.text
        assert result.json()["action"] is None
        return result.json()["text"]

    ask(
        "전체 예산 150만원, 문서 편집용으로 맞춰 주세요.",
        "build",
        budget_krw=1_500_000,
        uses=["문서 편집"],
    )
    assert session.conditions == {"budget_krw": 1_500_000, "uses": ["문서 편집"]}
    survey = dict(
        mode="new",
        budget=1_500_000,
        purposes=["other"],
        resolution="fhd",
        frameRate="60",
        workScale="basic",
        problems=[],
        problemNote="",
        owned={},
    )
    plan = client.post(path + "/plan", json={"survey": survey})
    assert plan.is_success, plan.text
    assert "문서 편집" in str(json.loads(requests[-1]["input"])["criteria"])
    assert requests[-1]["schema"]["properties"]["clarification"]["enum"] == [""]
    ask("만약 200만원으로 올리면요?", "what_if", trial_budget_krw=2_000_000)
    assert session.survey and session.conditions["budget_krw"] == 1_500_000
    assert json.loads(requests[-1]["input"])["current"]["scenario"] == {
        "trial_budget_krw": 2_000_000
    }
    ask("전체 예산을 180만원으로 변경해 주세요.", "change", budget_krw=1_800_000)
    assert session.survey is None and session.pending_survey
    assert session.conditions == {"budget_krw": 1_800_000, "uses": ["문서 편집"]}
    assert "1,800,000" in ask("확정한 예산이 얼마였죠?", "recall", budget_krw=2_000_000)
    assert [len(d["turns"]) for d in requests if "turns" in d] == [1, 3, 5, 5]
    assert not client.post(path + "/plan", json={"survey": survey}).is_success
    survey["budget"] = 1_800_000
    assert client.post(path + "/plan", json={"survey": survey}).is_success
    other = client.post(root)
    assert (
        app.state.pc_sessions.read(other.json()["session_id"], other.cookies.get(COOKIE)).conditions
        is None
    )


@pytest.mark.parametrize("local", ["v5/custom"], indirect=True)
def test_v5_excluding_the_shown_product_requires_replanning(local, catalog_snapshot, monkeypatch):
    plans, _ = local
    monkeypatch.setattr(service, "_read", lambda **kw: catalog_snapshot)
    survey = dict(
        mode="new",
        budget=1_900_000,
        purposes=["other"],
        resolution="fhd",
        frameRate="60",
        workScale="basic",
        problems=[],
        problemNote="",
        owned={},
    )
    root = "/api/pc-consult/sessions"
    with TestClient(create_app(), headers={"X-Buildwise-Customer-Session": "guest"}) as client:
        path = f"{root}/{client.post(root).json()['session_id']}"
        request = dict(survey=survey, selected={}, category="storage", budget=survey["budget"])

        def recommend():
            design = client.post(path + "/plan", json={"survey": survey})
            assert design.is_success, design.text
            result = client.post(path + "/candidates", json=request)
            assert result.is_success, result.text
            picks = [r["part"] for r in result.json()["passed"] if r["recommended"]]
            assert picks, result.json()["criteria"]
            return picks

        original = recommend()[0]
        plans.append(prediction("change", exclude=[original["name"]]) | {"model": "v5/custom"})
        answer = client.post(
            path + "/messages",
            json={"text": f"{original['name']} 제외하고 다른 제품으로 바꿔 주세요."},
        )
        assert answer.is_success and answer.json()["action"] is None, answer.text
        assert client.post(path + "/candidates", json=request).status_code == 409
        alternatives = recommend()
        assert alternatives and all(p["part_id"] != original["part_id"] for p in alternatives)


@pytest.mark.parametrize("local", ["v5/fixture"], indirect=True)
@pytest.mark.parametrize(
    ("label", "delegated", "expected"),
    [("accept", True, True), ("accept", False, False), ("recommend", True, False)],
)
def test_v5_selection_requires_both_model_decisions(local, monkeypatch, label, delegated, expected):
    plans, requests = local
    plans.append(prediction(label) | {"model": "v5/fixture"})
    survey = {"mode": "new", "budget": 1_000_000}
    shown = {"category": "cpu", "shown": ["가상 후보"]}
    shortlists = {"cpu": shown}
    assert service._candidate_step({**survey, "_preview": True}, shortlists) is None
    assert service._candidate_step(survey, {"cpu": {**shown, "shown": []}}) is None
    assert service._candidate_step(survey, None) is None
    assert service._candidate_step(None, shortlists) is None
    monkeypatch.setattr(service.candidate_answers, "shortlist_context", lambda *_: {})
    monkeypatch.setattr(advisor, "advise", lambda *_: {"text": "가상 응답"})

    def choose(schema, instruction, data):
        assert data["candidate_step"] == shown["category"]
        return schema(
            apply_recommended_build=delegated, category=None, requirement="", clarification=""
        )

    monkeypatch.setattr(designer, "generate", choose)
    message = "가상 고객 발화"
    answer = service.chat(message, survey, {}, [], shortlists)
    assert requests == [{"turns": [message], "selecting": True}]
    assert (answer.get("action") == "apply_recommended_build") is expected


def test_local_reply_receives_only_changed_fields_and_the_current_conditions(local):
    plans, requests = local
    previous = {"budget_krw": 1_430_000, "uses": ["가상 작업"], "prefer": ["저소음"]}
    plans.append(prediction("change", budget_krw=1_430_000, uses=["가상 작업"]))
    reply = service.chat("저소음 선호를 철회할게요.", None, {}, [], previous=previous)
    current = json.loads(requests[-1]["input"])["current"]
    assert current["condition_update"] == {"before": {"prefer": ["저소음"]}, "after": {}}
    assert (
        current["customer_conditions"]
        == reply["_conditions"]
        == {
            "budget_krw": 1_430_000,
            "uses": ["가상 작업"],
        }
    )
    assert previous["prefer"] == ["저소음"]

    plans.append(prediction("what_if", trial_budget_krw=2_170_000))
    trial = service.chat("만약 217만 원이면 어때요?", None, {}, [], previous=reply["_conditions"])
    current = json.loads(requests[-1]["input"])["current"]
    assert current["scenario"] == {"trial_budget_krw": 2_170_000}
    assert current["customer_conditions"] == reply["_conditions"]
    assert "condition_update" not in current
    assert "_conditions" not in trial


def test_withdrawal_ownership_and_exclusion():
    def change(state, question, **fields):
        return conditions.update(state, intent.Hint(**prediction("change", **fields)), question)

    state = change(
        {"prefer": ["흰색"], "keep": ["메모리", "SSD"]},
        "색은 상관없고 SSD만 유지할게요.",
        keep=["SSD"],
        exclude=["예시제조사"],
    )
    assert state == {"keep": ["SSD"], "exclude": ["예시제조사"]}
    with pytest.raises(flow.ClarificationNeeded):
        conditions.retained(state, {})
    row = dict(name="테스트 드라이브", brand="예시제조사", specs={"type": "SSD"})
    assert conditions.retained(state, {"storage": row}) == {"storage"}
    assert designer.below_minimum({"_conditions": state}, row)
    assert not conditions.matches(row, ["SS"])
    assert change(state, "재사용과 브랜드 조건을 모두 취소해요.") == {}
    assert change({}, "그래픽카드 40만원", budget_krw=400000, gpu_krw=400000) == {"gpu_krw": 400000}
    assert change({}, "총예산 100만원", budget_krw=2_000_000) == {}
    assert change(state, "만약 100만원으로 줄이면?", budget_krw=1_000_000) == state
    assert change({**state, "gpu_krw": 400_000}, "그래픽카드 예산 한도를 취소합니다.") == state
    assert change({}, "그래픽카드 판매가는 48만원입니다.", gpu_krw=480_000) == {}


@pytest.mark.parametrize(
    ("amount", "word"),
    [
        (95_000, "9만 5천 원"),
        (762_000, "76만2천원"),
        (762_000, "칠십육만 이천 원"),
        (2_030_000, "이백삼만 원"),
        (731_000, "칠십삼만천원"),
        (355_000, "35.5만원"),
        (304_500, "30만 4500원"),
    ],
)
def test_local_budget_requires_complete_amount_and_correct_role(amount, word):
    for label, field in (("전체 예산", "total"), ("GPU 예산", "gpu")):
        text = f"{label}은 {word}으로 확정할게요."
        assert quote_answers.confirmed_amount(text, field, amount)
        for other in ("total", "gpu"):
            assert not quote_answers.confirmed_amount(text, other, amount + 1000)
            assert not quote_answers.confirmed_amount(f"만약 {text}", other, amount)
            if other != field:
                assert not quote_answers.confirmed_amount(text, other, amount)
    assert quote_answers.gpu_amounts(f"총액 220만원, 그래픽카드 {word}, CPU 23만원", False) == {
        amount
    }
    assert not quote_answers.gpu_amounts(f"GPU -{word}", False)


def test_partial_money_or_unconfirmed_amount_cannot_replace_budget():
    for amount in (90_000, 5_000):
        assert not quote_answers.confirmed_amount("GPU 9만 5천원", "gpu", amount)
    assert not quote_answers.confirmed_amount("GPU 판매가 칠십오만 원", "gpu", 750_000)
    assert not quote_answers.gpu_amounts("GPU 32만 75천원", False)
    assert not quote_answers.gpu_amounts("GPU 이삼십만원", False)
    assert not quote_answers.withdrawn_amount("GPU 예산은 취소하지 마세요.", "gpu")


def test_withdrawal_with_carried_budget_and_only_budget_change():
    state = {"prefer": ["저소음"], "budget_krw": 1_590_000}
    hint = intent.Hint(**prediction("change", budget_krw=state["budget_krw"]))
    assert conditions.update(state, hint, "소음 조건을 철회할게요.") == {
        "budget_krw": state["budget_krw"]
    }
    assert conditions.update(state, hint, "총예산 159만원으로 확정해요.") == state
    assert conditions.update(state, hint, "소음 조건은 취소하지 말아 주세요.") == state
    empty = intent.Hint(**prediction("change"))
    assert conditions.update(state, empty, "기존 조건은 취소하지 마세요.") == state
    switch = intent.Hint(**prediction("change", items=["메모리"]))
    assert conditions.update({}, switch, "파워 말고 메모리로 바꿔요.") == {"items": ["메모리"]}


def test_local_chat_uses_model_search_terms_and_rejects_unknown_citations(local, monkeypatch):
    plans, requests = local
    queries = []

    def retrieve(query, context):
        queries.append(query)
        return "keyword", []

    monkeypatch.setattr(advisor, "_retrieve", retrieve)
    plans.append(prediction("spec", items=["가상 칩셋"]) | {"query": "가상 칩셋"})
    advisor.advise("그 부품 특징은 뭐예요?", {}, [])
    assert any("가상 칩셋" in query for query in queries)
    assert "_hint" not in requests[-1]["input"]
    reply = intent.Generation(
        model=RUN,
        text=json.dumps(
            dict(
                text="테스트",
                intent="chat",
                amount=None,
                grounding="documents",
                citations=["not-retrieved"],
            )
        ),
    )
    with pytest.raises(advisor.AdvisorError):
        advisor._parse_reply(reply, [])


def test_hybrid_version_pin_prevents_silent_fallback(local, monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.setenv("BUILDWISE_PC_INTENT", intent.LOCAL)
    local[0].append(prediction("spec") | {"model": "v3/test"})
    with pytest.raises(advisor.AdvisorError):
        intent.predict("이 제품 설명해 주세요", [])


@pytest.mark.parametrize(
    "bad",
    [
        prediction("recommend") | {"model": "v3/another"},
        prediction("what_if", trial_gpu_krw=True),
        prediction("recommend") | {"intent": "accept"},
        prediction("unclear", ask="usage") | {"ask": None},
        prediction("build", exclude=["x"], prefer=["x"]),
        prediction("spec", authoritative_price=123),
    ],
)
def test_invalid_worker_never_uses_external_generation(local, bad):
    local[0].append(bad)
    with pytest.raises(advisor.AdvisorError):
        service.chat("어떤 제품이 좋을까요?", None, {}, [])
    assert len(local[1]) == 1


def test_worker_timeout_or_forged_citation_stops_generation(local, monkeypatch):
    def timeout(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(intent, "_worker", timeout)
    with pytest.raises(advisor.AdvisorError):
        designer.generate(designer.Preference, "", {})
    with pytest.raises(advisor.AdvisorError):
        intent.predict("테스트", [])
    decision = dict(
        index=1,
        suitable=True,
        improves=True,
        reason="가상 추천",
        spec_fields=["capacity"],
        citations=["other"],
    )
    data = dict(
        documents=[{"chunk_key": "other"}],
        candidates=[(1, dict(specs={"capacity": 8})), (2, dict(specs={}, memory_qvl=["other"]))],
    )

    def worker(*args, **kwargs):
        outputs = {"1": decision, "2": dict(decision, index=2, spec_fields=[])}
        return json.dumps(dict(model=RUN, text=json.dumps(outputs)))

    monkeypatch.setattr(intent, "_worker", worker)
    with pytest.raises(advisor.AdvisorError):
        designer.generate(designer.Assessments, "", data)
    decision["citations"] = []
    assert len(designer.generate(designer.Assessments, "", data).decisions) == 2


@pytest.mark.parametrize(
    "failure", ["down", "timeout", "http", "large", "cut", "duplicate", "inner"]
)
def test_local_transport_failure_closes_connection_without_external_retry(monkeypatch, failure):
    monkeypatch.setenv("BUILDWISE_PC_PROVIDER", intent.LOCAL)
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.setenv("BUILDWISE_PC_EXPECTED_RUN", RUN)
    monkeypatch.setattr(advisor, "_request_openai", lambda *_: pytest.fail("external call"))
    connection = Mock()
    monkeypatch.setattr(intent, "HTTPConnection", lambda *a, **kw: connection)
    response = connection.getresponse.return_value
    response.status = 503 if failure == "http" else 200
    if failure == "down":
        connection.request.side_effect = ConnectionRefusedError
    if failure == "timeout":
        connection.getresponse.side_effect = TimeoutError
    body = json.dumps(prediction("build", budget_krw=1_100_000))
    if failure == "inner":
        body = body.replace('"budget_krw":', '"budget_krw": 10,"budget_krw":')
    wire = json.dumps({"text": body}).encode()
    if failure == "large":
        wire += b" " * 8193
    if failure == "cut":
        wire = wire[:-1]
    if failure == "duplicate":
        wire = b'{"text":"ignored",' + wire[1:]
    response.read.return_value = wire
    with pytest.raises(advisor.AdvisorError):
        service.chat("신규 조립을 상담하고 싶어요", None, {}, [])
    connection.close.assert_called_once()
    connection.request.assert_called_once()


def test_bad_structured_payload_cannot_trigger_automatic_selection(local, monkeypatch):
    payload = '{"apply_recommended_build": false,"apply_recommended_build":true,"category":null,"requirement":"","clarification":""}'
    monkeypatch.setattr(
        intent, "_worker", lambda *_a, **_kw: json.dumps({"model": RUN, "text": payload})
    )
    with pytest.raises(advisor.AdvisorError):
        designer.generate(designer.Preference, "", {})


def test_partial_correction_preserves_unrelated_constraints_and_clears_conflicts():
    prior = dict(
        uses=["코딩"],
        prefer=["저소음", "흰색"],
        exclude=["가상 제조사"],
        keep=["SSD"],
        budget_krw=1720000,
        resolution="FHD",
    )
    hint = intent.Hint(**prediction("change", prefer=["저소음"]))
    state = conditions.update(prior, hint, "조용해야 한다는 조건은 취소해 주세요. 금액은 그대로요.")
    assert state == {**prior, "prefer": ["흰색"]}
    assert prior["prefer"] == ["저소음", "흰색"]
    hint = intent.Hint(**prediction("change", prefer=["가상 제조사"]))
    assert conditions.update(state, hint, "가상 제조사를 선호할게요.") == {
        **{k: v for k, v in state.items() if k != "exclude"},
        "prefer": ["흰색", "가상 제조사"],
    }


def test_reject_false_budget_claims_without_changing_price_or_scenario(local, monkeypatch):
    plans, _ = local
    prior = {"budget_krw": 1720000, "gpu_krw": 600000}
    for text in ("예산을 300만원으로 변경했습니다.", "그래픽카드 예산은 172만 원입니다."):
        plans.append(prediction("what_if", trial_budget_krw=3000000))
        monkeypatch.setattr(
            service, "_chat", Mock(return_value={"text": text, "action": "apply_recommended_build"})
        )
        answer = service.chat("300만 원으로 올리면요?", None, {}, [], previous=prior)
        assert "1,720,000원" in answer["text"] and "600,000원" in answer["text"]
        assert "action" not in answer and "_conditions" not in answer
    for text in (
        "예산을 300만원으로 올리면 선택지가 늘어요.",
        "그래픽카드 가격은 54만원입니다.",
        "본체 예산 172만 원, GPU 한도 60만 원입니다.",
    ):
        assert not quote_answers.conflicting_budget(text, prior)


def test_reviewed_history_allows_standard_sizing_only_without_extra_constraints():
    survey = dict(
        mode="new",
        purposes=["other"],
        workScale="basic",
        problemNote="가상 사무용",
        _history=[{"role": "user", "content": "본체 예산을 올려서 다시 설계해 주세요."}],
    )
    assert not designer.catalog_minima(survey)
    survey["_design"] = {
        "survey_note": survey["problemNote"],
        "reviewed_history": list(survey["_history"]),
    }
    assert designer.catalog_minima(survey)
    assert not designer.catalog_minima(
        {**survey, "_history": [*survey["_history"], {"role": "user", "content": "새 조건"}]}
    )
    assert not designer.catalog_minima({**survey, "_conditions": {"exclude": ["테스트 제조사"]}})
    assert not designer.catalog_minima({**survey, "problemNote": "추가 작업"})


def test_verified_build_requires_full_pass_completed_workflow_and_one_original():
    source = dict(title="가상 호환표", url="https://example.test/qvl")
    memory = dict(code="RAM_QVL", status="PASS", message="테스트", sources=[source])
    valid = dict(status="PASS", workflow_status="completed", checks=[memory])
    service._require_verified_build(valid)
    for checks in (
        [],
        [memory, memory],
        [dict(memory, sources=[])],
        [dict(memory, sources=[dict(source, url="https://")])],
        [memory, dict(memory, code="OTHER", status="PENDING")],
        [dict(memory, status="CONDITIONAL")],
    ):
        with pytest.raises(flow.InputError):
            service._require_verified_build(dict(valid, checks=checks))
    with pytest.raises(flow.InputError):
        service._require_verified_build(dict(valid, workflow_status=None))


def test_budget_redesign_acknowledges_request_without_promising_parts(local, monkeypatch):
    plans, _ = local
    plans.append(prediction("change", budget_krw=2127000))
    monkeypatch.setattr(
        service,
        "_chat",
        Mock(return_value={"text": "지금 부품은 그대로 둬도 될까요?", "sources": []}),
    )
    answer = service.chat(
        "전체 예산을 212만 7천 원으로 바꿔서 재설계해 주세요.", {"budget": 1900000}, {}, []
    )
    assert "2,127,000원" in answer["text"] and "?" not in answer["text"]
    assert answer["_conditions"]["budget_krw"] == 2127000
    for text in (
        "GPU 예산을 100만원으로 재설계해 줘",
        "총예산 100만원이면 재설계할까?",
        "예산 10만원 더 올려서 다시 설계해줘",
        "모니터 포함 예산 200만원으로 재설계해 줘",
    ):
        assert quote_answers.redesign_budget(text) is None


def test_withdrawing_one_owned_part_retains_others():
    prior = {"keep": ["SSD", "파워"], "prefer": ["흰색", "저소음"], "fps": 60}
    hint = intent.Hint(**prediction("change"))
    assert conditions.update(prior, hint, "SSD 재사용과 소음 선호는 취소합니다.") == {
        "keep": ["파워"],
        "prefer": ["흰색"],
        "fps": 60,
    }
