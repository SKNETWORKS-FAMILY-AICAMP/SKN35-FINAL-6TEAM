"""명시한 호출 예산 안에서 고정 입력을 생성기에 재생한다. 운영 설정을 바꾸지 않는다."""

import argparse
import json
import random
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from unittest.mock import patch

from app.consultation import llm
from app.domains.hardware.pc_consultation import advisor as pc
from app.domains.interior.consultation import generation, retrieval
from cases import HERE, MODEL, MODES, dump, read, validate

request = llm.request_openai
context = threading.local()


class Budget:
    """단일 실행 프로세스 전용. 실패한 전송도 재실행 때 한도에 포함한다."""

    def __init__(self, folder, max_new):
        self.log = folder / "calls.jsonl"
        self.lock = threading.Lock()
        self.count = len(read(self.log)) if self.log.exists() else 0
        # 사전 연결 확인과 모델 목록 조회 5건을 제외한 총 한도. 답변과 채점이 공유한다.
        if not 1 <= max_new <= 300:
            raise ValueError("한 번에 1~300회만 허용합니다.")
        self.limit = min(645, self.count + max_new)

    def send(self, key, payload, label):
        if payload["model"] != MODEL or payload["store"] is not False:
            raise ValueError("모델·저장 설정 불일치")
        with self.lock:
            if self.count >= self.limit:
                raise llm.ModelError("호출 한도 도달")
            self.count += 1
            with self.log.open("a", encoding="utf-8") as file:
                file.write(dump({"number": self.count, "job": label}))
        response = request(key, payload)
        if not response.get("model", "").startswith(MODEL):
            raise llm.ModelError("응답 모델 불일치")
        return response


def send(key, payload):
    # 최초 답변 기준으로 통일한다. 가구의 선택적 문장 단축은 유효한 초안으로 돌아간다.
    if context.sent:
        raise llm.ModelError("추가 생성 생략")
    context.sent = True
    if context.retry_pc:
        # advisor.advise의 재시도 지침을 이전 실행에서 형식 오류가 난 항목에만 적용한다.
        payload["instructions"] += (
            " 본문에 인용번호나 키를 표시하지 않는다. 실제 근거 키는 citations에만 넣고, 인용이 있을 때만 grounding을 documents로 반환한다."
        )
        if context.retry_pc >= 2:
            # 서비스의 두 시도가 모두 실패한 경우 평가용 복구임을 횟수로 구분한다.
            payload["instructions"] += (
                " 출력 검증 규칙을 적용한다. grounding이 clarification, insufficient, catalog이면 반드시 citations=[]이다."
                " citations가 비어 있지 않으면 반드시 grounding=documents이다. 본문에 URL을 쓰지 않는다."
            )
    result = context.budget.send(key, payload, context.label)
    context.response = result
    return result


def fixed_search(question, _context):
    return context.plan["route"], context.plan["inputs"]


def answer(row, plan, budget, retry_pc):
    context.retry_pc = retry_pc
    context.plan = plan
    context.label = row["id"] + "/" + plan["mode"]
    context.budget = budget
    context.sent = False
    context.response = {}
    question = row["turns"][-1]
    start = time.perf_counter()
    record = {k: v for k, v in plan.items() if k != "inputs"}
    try:
        if row["domain"] == "pc":
            out = pc.advise(question, {}, [])
            text = out["text"]
            cited = [d["chunk_key"] for d in out["sources"]]
        else:
            history = [{"role": "user", "content": s} for s in row["turns"][:-1]]
            data = plan["inputs"]
            cards = [retrieval.Evidence(**d) for d in data["cards"]]
            text, _ = generation.compose(
                question,
                history,
                data["conditions"],
                cards,
                facts=data["facts"],
                seller_sources=[],
            )
            # 같은 URL이 여러 카드에 있을 수 있어, 응답의 원래 문서 번호로 역추적한다.
            raw = "".join(
                p["text"]
                for m in context.response["output"]
                if m.get("role") == "assistant"
                for p in m["content"]
                if p["type"] == "output_text"
            )
            shown = generation.applicable_cards(question, history, cards)
            record["keys"] = [c.key for c in shown]
            references = [c.key for c in shown for _ in c.sources]
            cited = list(
                dict.fromkeys(references[i] for i in json.loads(raw)["citations"])
            )
        if not set(cited) <= set(plan["keys"]):
            raise ValueError("제공하지 않은 문서를 인용했습니다.")
        record.update(text=text, cited=cited, model=context.response["model"])
    except llm.ModelError as exc:
        record.update(error=str(exc))
    usage = context.response.get("usage", {})
    record.update(
        answer_ms=round(1000 * (time.perf_counter() - start), 2),
        tokens=[usage.get("input_tokens"), usage.get("output_tokens")],
    )
    return record


def main(folder, max_new, workers, domain):
    rows = read(HERE / "cases.jsonl")
    validate(rows)
    cases = {r["id"]: r for r in rows if r["domain"] == domain}
    plans = [r for m in MODES for r in read(folder / f"{domain}-{m}.jsonl")]
    keys = {(r["id"], r["mode"]) for r in plans}
    if keys != {(k, m) for k in cases for m in MODES} or len(keys) != len(plans):
        raise ValueError("조건별 입력 누락 또는 중복")
    if (
        not llm.enabled()
        or generation.local_enabled()
        or (domain == "pc" and pc.provider() != "openai")
    ):
        raise ValueError("OpenAI 상담 설정을 확인해 주세요.")
    budget = Budget(folder, max_new)
    history = folder / "answers.jsonl"
    prior = read(history) if history.exists() else []
    finished = {(r["id"], r["mode"]) for r in prior if "error" not in r}
    retry = Counter(
        (r["id"], r["mode"]) for r in prior if r.get("error") == "추가 생성 생략"
    )
    tasks = [p for p in plans if (p["id"], p["mode"]) not in finished]
    random.Random(20261214).shuffle(tasks)
    tasks = tasks[: max(0, budget.limit - budget.count)]
    print("pending", len(tasks), "prior", budget.count, flush=True)
    errors = Counter()
    with (
        patch.object(pc, "MODEL", MODEL),
        patch.object(llm, "MODEL", MODEL),
        patch.object(pc, "_retrieve", fixed_search),
        patch.object(pc, "_request_openai", send),
        patch.object(llm, "request_openai", send),
        history.open("a", encoding="utf-8") as file,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):
        jobs = [
            pool.submit(
                answer,
                cases[p["id"]],
                p,
                budget,
                retry[p["id"], p["mode"]] if domain == "pc" else 0,
            )
            for p in tasks
        ]
        for i, job in enumerate(as_completed(jobs), 1):
            if job.cancelled():
                continue
            result = job.result()
            file.write(dump(result))
            file.flush()
            if "error" in result:
                errors[result["error"]] += 1
                if (
                    any(
                        x in result["error"]
                        for x in ("HTTP 429", "HTTP 401", "HTTP 404")
                    )
                    or sum(errors.values()) >= 10
                ):
                    for pending in jobs:
                        pending.cancel()
            if i % 25 == 0 or i == len(tasks) or "error" in result:
                print(i, len(tasks), dict(errors), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument(
        "--max-new",
        type=int,
        required=True,
        help="이번 실행에서 추가로 허용할 API 호출 수",
    )
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--domain", choices=("pc", "interior"), required=True)
    args = p.parse_args()
    main(args.folder, args.max_new, args.workers, args.domain)
