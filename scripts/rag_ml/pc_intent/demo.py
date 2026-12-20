"""PC 구매 상담의 실제 로컬 추론과 자동 견적을 관찰하는 루프백 전용 시연 도구."""

import argparse
import json
import os
import subprocess
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from time import monotonic
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import UUID

import catalog_benchmark as bench
from app.api.pc_sessions import COOKIE
from app.contracts.pc_consult import Survey
from app.domains.hardware.pc_consultation import advisor, intent, quote_answers, service
from app.domains.hardware.pc_consultation.catalog import LABELS
from app.main import create_app
from blind import identify, local_env
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field
from run import dumps, unique_fields

HERE = Path(__file__).resolve().parent


def scenarios():
    raw = subprocess.run(
        ["node", str(HERE / "rehearsal.cjs")],
        capture_output=True,
        timeout=30,
        check=True,
    ).stdout
    cases = {}
    for case in json.loads(raw):
        key = case["id"]
        survey = Survey.model_validate(case["survey"])
        facts = (
            survey.budget / 10000,
            survey.purposes,
            survey.resolution,
            survey.frameRate,
            survey.workScale,
        )
        if key in cases or facts != bench.DEFAULT_CASES.get(key):
            raise ValueError(f"{key} 화면에서 추출한 설문을 확인하세요.")
        cases[key] = case
    if cases.keys() != bench.DEFAULT_CASES.keys():
        raise ValueError("누락된 리허설 사례가 있습니다.")
    return cases


def dialogues():
    """별도로 작성한 가상 상담이다. 기대 조건은 채점에만 사용한다."""
    cases = json.loads(
        (HERE / "dialogues.json").read_text("utf8"), object_pairs_hook=unique_fields
    )
    if not cases or any(len(turns) < 2 for turns in cases.values()):
        raise ValueError("다중 대화 검수 문항이 필요합니다.")
    for turns in cases.values():
        for turn in turns:
            Request(question=turn["text"])
            intent.Plan.model_validate(turn["plan"])
            state = turn["state"]
            intent.Plan.model_validate(
                {
                    "intent": "change",
                    **{k: v for k, v in state.items() if v is not None},
                }
            )
            if "recall" in turn and not isinstance(state.get(turn["recall"]), int):
                raise ValueError("회상할 확정 금액이 없습니다.")
    return cases


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str | None = Field(default=None, min_length=1, max_length=2000)
    session: UUID | None = None
    case: str | None = None


def memory_evidence(validation):
    bench.require_pass(validation)
    memory = [c for c in validation["checks"] if c["code"] == "RAM_QVL"]
    if len(memory) != 1 or not any(
        s["title"].strip()
        and (url := urlsplit(s["url"])).scheme == "https"
        and url.hostname
        for s in memory[0]["sources"]
    ):
        raise bench.Stopped("메모리 QVL 원문 근거를 확인할 수 없습니다.")
    return memory[0]


def execute(client, run, request, cases, send, *, expected_worker=None):
    """Run one guest operation. Observers forward calls unchanged and never choose a product."""
    start = monotonic()
    counts = Counter()
    predict, generate = intent.predict, intent.generate
    retrieve, read, post = advisor._retrieve, service._read, bench.post
    quote = None

    def event(kind, **values):
        send({"event": kind, "elapsed": round(monotonic() - start, 2), **values})

    def observe_plan(question, history, **options):
        before = monotonic()
        hint = predict(question, history, **options)
        if not hint or not hint.plan or hint.model != run:
            raise advisor.AdvisorError(
                "지정한 로컬 모델의 조건 추출을 확인할 수 없습니다."
            )
        counts["plan"] += 1
        event(
            "plan",
            model=hint.model,
            seconds=round(monotonic() - before, 3),
            history=len(history),
            plan=hint.plan.model_dump(exclude_none=True),
            query=hint.query,
        )
        return hint

    def observe_generation(payload):
        before = monotonic()
        answer = generate(payload)
        if answer.model != run:
            raise advisor.AdvisorError("기본 모델 실행명이 다릅니다.")
        counts["structured"] += 1
        event(
            "generation",
            schema=payload["text"]["format"]["name"],
            seconds=round(monotonic() - before, 3),
        )
        return answer

    def observe_search(query, context):
        before = monotonic()
        mode, docs = retrieve(query, context)
        counts["search"] += 1
        counts["documents"] += len(docs)
        event(
            "search",
            mode=mode,
            query=query,
            seconds=round(monotonic() - before, 3),
            total=len(docs),
            sources=[{"title": d["title"], "url": d["url"]} for d in docs],
        )
        return mode, docs

    def observe_market(**options):
        market = read(**options)
        counts["catalog"] += 1
        event(
            "catalog",
            total=len(market.parts),
            category=LABELS.get(options.get("category")),
        )
        return market

    def observe_post(client, path, **body):
        nonlocal quote
        if path.endswith("/messages") and request.case:
            event("delegation", text=body["text"])
        reply = post(client, path, **body)
        if path.endswith("/quotes"):
            quote = reply
        return reply

    def observe_step(**step):
        if "picked" in step:
            event(
                "pick",
                category=LABELS[step["stage"]],
                items=step["picked"],
                sources=step["sources"],
                reason=step["reason"],
                references=step["references"],
            )
        elif step["stage"] == "plan":
            event("design", budget=sum(step["allocations"].values()))

    def deny(*args, **kwargs):
        counts["blocked"] += 1
        raise advisor.AdvisorError("외부 API 호출을 차단했습니다.")

    try:
        event("start", expected=run)
        worker = identify(run)
        if expected_worker is not None and worker != expected_worker:
            raise bench.Stopped("검수 시작 시점과 다른 워커입니다.")
        event("worker", model=worker.model, adapter=worker.adapter_sha256[:12])
        with (
            patch.object(intent, "predict", observe_plan),
            patch.object(intent, "generate", observe_generation),
            patch.object(advisor, "_retrieve", observe_search),
            patch.object(advisor, "_request_openai", deny),
            patch.object(service, "_read", observe_market),
            patch.object(bench, "post", observe_post),
            patch.object(bench, "emit", observe_step),
        ):
            if request.case:
                case = cases[request.case]
                survey = case["survey"]
                result = {"case": request.case, "lines": []}
                event(
                    "survey",
                    opening=case["opening"],
                    answer=case["answer"],
                    budget=survey["budget"],
                )
                bench.evaluate_survey(
                    client, result, survey, delegation=case["delegation"]
                )
                if (
                    not quote
                    or result["stage"] != "completed"
                    or not all(
                        counts[k]
                        for k in (
                            "plan",
                            "structured",
                            "catalog",
                            "search",
                            "documents",
                        )
                    )
                ):
                    raise bench.Stopped(
                        "필수 추론·검색·상품 조회 또는 견적이 누락됐습니다."
                    )
                validation = quote["validation"]
                outcome = {
                    "total": result["amount"],
                    "budget": survey["budget"],
                    "status": validation["status"],
                    "checks": len(validation["checks"]),
                    "memory": memory_evidence(validation),
                    "parts": [
                        {
                            "category": LABELS[p["role"]],
                            "name": p["name"],
                            "price": p["price"],
                            "price_status": p["price_status"],
                        }
                        for p in result["lines"]
                    ],
                }
            else:
                session = (
                    str(request.session)
                    if request.session
                    else post(client, bench.ROOT)["session_id"]
                )
                reply = post(
                    client, f"{bench.ROOT}/{session}/messages", text=request.question
                )
                if reply.get("action") or not reply["text"].strip():
                    raise bench.Stopped(
                        "자유 상담에서 예기치 않은 선택이나 빈 답변이 발생했습니다."
                    )
                outcome = {
                    "session": session,
                    "text": reply["text"],
                    "sources": reply["sources"],
                }
        if counts["blocked"] or identify(run) != worker:
            raise bench.Stopped("워커 변경 또는 외부 호출 시도가 감지됐습니다.")
        event("done", counts=dict(counts), **outcome)
        return True
    except (bench.Stopped, advisor.AdvisorError) as exc:
        message = str(exc)
    except ValueError:
        message = "로컬 모델 연결, 실행명 또는 출력 형식을 확인하세요."
    except (RuntimeError, OSError, KeyError, TypeError, AssertionError) as exc:
        message = f"시연을 중단했습니다. 오류 유형 {type(exc).__name__}"
    event("error", message=message, counts=dict(counts))
    return False


def review_dialogue(client, worker, turns, send):
    session = None
    passed = True
    prior = {}
    for number, turn in enumerate(turns, 1):
        trace = []
        request = Request(session=session, question=turn["text"])
        if not execute(
            client, worker.model, request, {}, trace.append, expected_worker=worker
        ):
            send({"turn": number, **trace[-1]})
            return False
        reply = trace[-1]
        session = reply["session"]
        cookie = client.cookies.get(COOKIE, path=f"{bench.ROOT}/{session}")
        guest = client.app.state.pc_sessions.read(session, cookie)
        state = guest.conditions or {}
        plans = [e for e in trace if e["event"] == "plan"]
        plan = plans[0]["plan"] if len(plans) == 1 else {}
        errors = []
        if not plan or plans[0]["history"] != 2 * (number - 1):
            errors.append("의도 호출 또는 대화 이력")
        for key, actual in (("plan", plan), ("state", state)):
            errors.extend(
                f"{key}.{k}" for k, v in turn[key].items() if actual.get(k) != v
            )
        for key in (prior.keys() | state.keys()) - turn["state"].keys():
            if key in prior and state.get(key) != prior[key]:
                errors.append(f"기존 조건 변경 {key}")
            elif key not in prior and key in {
                "budget_krw",
                "gpu_krw",
                "exclude",
                "keep",
                "prefer",
                "items",
            }:
                errors.append(f"요청하지 않은 조건 {key}")
        prior = dict(state)
        if quote_answers.conflicting_budget(reply["text"], state):
            errors.append("응답 예산 불일치")
        if (ask := turn["plan"].get("ask")) and reply["text"] != intent.QUESTIONS[ask]:
            errors.append("추가 질문")
        if (key := turn.get("recall")) and f"{turn['state'][key]:,}원" not in reply[
            "text"
        ]:
            errors.append("회상 금액")
        send(
            {
                "turn": number,
                "question": turn["text"],
                "plan": plan,
                "state": state,
                "answer": reply["text"],
                "elapsed": reply["elapsed"],
                "errors": errors,
            }
        )
        if errors:
            passed = False
    return passed


def serve(client, run, cases, port):
    # Observers are process-wide. Only the isolated demo process installs them.
    busy = Lock()
    host = f"127.0.0.1:{port}"
    config = {
        "run": run,
        "cases": [
            {"id": c["id"], "label": c["label"], "budget": c["survey"]["budget"]}
            for c in cases.values()
        ],
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def headers_for(self, mime):
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
            )
            self.end_headers()

        def do_GET(self):
            if self.headers.get("Host") != host or self.path not in ("/", "/config"):
                return self.send_error(404)
            if self.path == "/":
                self.headers_for("text/html")
                self.wfile.write((HERE / "demo.html").read_bytes())
            else:
                self.headers_for("application/json")
                self.wfile.write(dumps(config).encode())

        def do_POST(self):
            if (
                self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.path != "/events"
                or self.headers.get_content_type() != "application/json"
            ):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16384:
                    raise ValueError
                req = Request.model_validate(
                    json.loads(self.rfile.read(size), object_pairs_hook=unique_fields)
                )
                if req.case is not None:
                    if (
                        req.case not in cases
                        or req.question is not None
                        or req.session is not None
                    ):
                        raise ValueError
                elif not req.question or not req.question.strip():
                    raise ValueError
            except (ValueError, RecursionError, TypeError):
                return self.send_error(400)
            if not busy.acquire(blocking=False):
                return self.send_error(409)
            try:
                self.headers_for("application/x-ndjson")
                execute(
                    client,
                    run,
                    req,
                    cases,
                    lambda data: self.wfile.write((dumps(data) + "\n").encode()),
                )
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                busy.release()

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"시연 화면 http://{host}", flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-run")
    parser.add_argument("--port", type=int, default=18763)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--rehearse", action="store_true")
    args = parser.parse_args()
    cases = scenarios()
    if args.check:
        chats = dialogues()
        print(
            f"화면 입력 {len(cases)}건, 가상 대화 {len(chats)}건 "
            f"{sum(map(len, chats.values()))}개 발화 형식 검사 통과. 모델과 DB는 호출하지 않았습니다."
        )
        return
    if not args.expected_run or not 1 <= args.port <= 65535 or args.port == 18762:
        parser.error("실행명과 시연 포트를 확인하세요.")
    run = args.expected_run
    with (
        patch.dict(os.environ, local_env(run)),
        TestClient(
            create_app(), headers={"X-Buildwise-Customer-Session": "guest"}
        ) as client,
    ):
        if not args.rehearse:
            return serve(client, run, cases, args.port)
        passed = 0
        for name in cases:

            def emit(data, name=name):
                print(dumps({"case": name, **data}), flush=True)

            passed += execute(client, run, Request(case=name), cases, emit)
        print(dumps({"run": run, "passed": passed, "total": len(cases)}))
        if passed != len(cases):
            raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise SystemExit(
            f"실행 환경과 프런트엔드 Node 설치를 확인하세요. {exc}"
        ) from None
