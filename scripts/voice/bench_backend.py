"""상담 한 턴에서 시간이 어디에 쓰이는지 잽니다. 앱 코드는 고치지 않습니다.

실행 중에만 함수 바깥에 시간 재기를 씌우고(monkeypatch), TestClient 로 실제 앱을 공용 TiDB·OpenAI 에 붙여 돌립니다.
결과는 JSON 줄(턴마다 단계별 ms, 모델 호출 토큰 수, 답 앞 400자)입니다.

실행(저장소 루트에서, .env 에 PARTS_MYSQL_* · OPENAI_API_KEY · BUILDWISE_CONSULTATION_PROVIDER=openai 필요):
  PYTHONPATH=backend uv run --directory backend --frozen python ../scripts/voice/bench_backend.py       --out ../tmp/voice/backend.jsonl --reps 3 --flow
검색 모델 캐시가 다른 곳에 있으면 BUILDWISE_RAG_MODEL_CACHE 로 가리킵니다.
비용: 상담 1턴에 gpt-5-mini 1~2회(약 0.002~0.006달러). --flow 는 설문 분석·후보 조회까지 더 부릅니다.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.domains.hardware.pc_consultation import (
    advisor,
    candidate_answers,
    designer,
    service,
)
from app.main import create_app

SPANS: list[dict] = []
LOCK = threading.Lock()


def wrap(module, name, label=None, detail=None):
    original = getattr(module, name, None)
    if original is None:
        print(f"skip {module.__name__}.{name}", file=sys.stderr)
        return

    def timed(*args, **kwargs):
        start = time.perf_counter()
        extra = {}
        try:
            result = original(*args, **kwargs)
            if detail:
                extra = detail(args, kwargs, result)
            return result
        finally:
            with LOCK:
                SPANS.append(
                    {
                        "span": label or f"{module.__name__.rsplit('.', 1)[-1]}.{name}",
                        "ms": round((time.perf_counter() - start) * 1000, 1),
                        **extra,
                    }
                )

    setattr(module, name, timed)


def openai_detail(args, kwargs, result):
    payload = args[1] if len(args) > 1 else kwargs.get("payload", {})
    usage = (result or {}).get("usage") or {}
    return {
        "schema": payload.get("text", {}).get("format", {}).get("name"),
        "model": payload.get("model"),
        "in_tokens": usage.get("input_tokens"),
        "out_tokens": usage.get("output_tokens"),
        "reasoning_tokens": (usage.get("output_tokens_details") or {}).get("reasoning_tokens"),
    }


def install():
    wrap(advisor, "_request_openai", "openai.responses", openai_detail)
    wrap(advisor, "_retrieve", "rag.retrieve")
    wrap(advisor, "advise", "advisor.advise")
    wrap(designer, "generate", "designer.generate")
    wrap(designer, "design", "designer.design")
    wrap(designer, "assess", "designer.assess")
    wrap(candidate_answers, "answer_question", "candidate_answers")
    wrap(service, "_read", "db.read")
    wrap(service, "chat", "service.chat")
    wrap(service, "plan", "service.plan")
    wrap(service, "candidates", "service.candidates")
    wrap(service, "quote", "service.quote")
    wrap(service, "_evaluate", "service.evaluate")


CHAT_NO_SURVEY = [
    ("greeting", "안녕하세요"),
    ("general", "게임용 그래픽카드는 뭘 보면 돼요?"),
    ("compare", "RTX 5070이랑 RX 9070 XT 중에 뭐가 나아요?"),
    ("budget", "예산 150만 원으로 게임용 컴퓨터 맞추고 싶어요"),
    ("stock", "오늘 주문하면 언제 받아요?"),
]
CHAT_WITH_BUILD = [
    ("build_ok", "지금 고른 조합 괜찮아요?"),
    ("build_price", "지금 합계가 얼마예요?"),
]
SURVEY = {
    "mode": "new",
    "budget": 1_500_000,
    "purposes": ["gaming"],
    "resolution": "qhd",
    "frameRate": "144",
    "workScale": "basic",
    "problems": [],
    "problemNote": "",
    "owned": {},
}


def turn(client, url, kind, label, method, path, body, out):
    del SPANS[:]
    start = time.perf_counter()
    response = client.request(method, url + path, json=body)
    total = round((time.perf_counter() - start) * 1000, 1)
    record = {
        "kind": kind,
        "label": label,
        "status": response.status_code,
        "http_ms": total,
        "spans": list(SPANS),
    }
    if path == "/messages" and response.status_code == 200:
        text = response.json().get("text", "")
        record["reply_chars"] = len(text)
        record["reply"] = text[:400]
    out.write(json.dumps(record, ensure_ascii=False) + "\n")
    out.flush()
    print(f"{kind:8} {label:12} {response.status_code} {total:8.0f} ms", file=sys.stderr)
    return response


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument(
        "--flow", action="store_true", help="also plan + candidates + chat on a build"
    )
    args = parser.parse_args()
    install()
    client = TestClient(create_app())
    with Path(args.out).open("a", encoding="utf-8") as out:
        # warm-up: first call builds the in-memory search index in a background thread
        session = client.post("/api/pc-consult/sessions").json()
        url = f"/api/pc-consult/sessions/{session['id']}" if "id" in session else None
        if url is None:
            url = f"/api/pc-consult/sessions/{session['session_id']}"
        deadline = time.time() + 120
        while time.time() < deadline:
            _, ready = advisor._start_index()
            if ready.done():
                break
            time.sleep(0.5)
        print("index ready:", advisor._index()[2] is not None, file=sys.stderr)
        for _ in range(args.reps):
            session = client.post("/api/pc-consult/sessions").json()
            sid = session.get("id") or session.get("session_id")
            url = f"/api/pc-consult/sessions/{sid}"
            for label, text in CHAT_NO_SURVEY:
                turn(client, url, "chat", label, "POST", "/messages", {"text": text}, out)
        if args.flow:
            session = client.post("/api/pc-consult/sessions").json()
            sid = session.get("id") or session.get("session_id")
            url = f"/api/pc-consult/sessions/{sid}"
            plan = turn(client, url, "plan", "plan", "POST", "/plan", {"survey": SURVEY}, out)
            allocations = (
                (plan.json() or {}).get("allocations", {}) if plan.status_code == 200 else {}
            )
            selected = {}
            for category in ("cpu", "gpu"):
                body = {
                    "survey": SURVEY,
                    "selected": selected,
                    "category": category,
                    "budget": int(allocations.get(category, 400_000)),
                }
                res = turn(client, url, "cands", category, "POST", "/candidates", body, out)
                if res.status_code == 200:
                    items = res.json().get("candidates") or res.json().get("items") or []
                    if items:
                        first = items[0]
                        pid = (
                            first.get("id")
                            or first.get("part_id")
                            or (first.get("part") or {}).get("id")
                        )
                        if pid:
                            selected[category] = pid
            for label, text in CHAT_WITH_BUILD:
                body = {"text": text, "survey": SURVEY, "selected": selected}
                turn(client, url, "chat+", label, "POST", "/messages", body, out)


if __name__ == "__main__":
    main()
