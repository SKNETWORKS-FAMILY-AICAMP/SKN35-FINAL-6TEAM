"""가구 하이브리드의 검색 입력을 고정하고 초안과 실제 편집 결과를 각각 비교한다."""

import argparse
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from statistics import mean
from unittest.mock import patch

import judge
from app.consultation import llm
from app.domains.interior.consultation import generation
from app.domains.interior.consultation.retrieval import Evidence
from cases import HERE, MODEL, dump, read, validate
from run import Budget

LIMIT = 150
state = threading.local()


def dataset():
    rows = read(HERE / "cases.jsonl")
    validate(rows)
    cases = {r["id"]: r for r in rows if r["domain"] == "interior"}
    old = {
        r["id"]: r
        for r in read(HERE / "results.jsonl")
        if r["mode"] == "hybrid" and r["id"] in cases
    }
    if cases.keys() != old.keys():
        raise ValueError("기존 답변 누락")
    return cases, old


def fixed_inputs(path, old):
    plans = read(path)
    if len(plans) != len(old) or {p["id"] for p in plans} != old.keys():
        raise ValueError("검색 입력 누락 또는 중복")
    for p in plans:
        data = p["inputs"]
        if (
            p["mode"] != "hybrid"
            or p["keys"] != old[p["id"]]["keys"]
            or p["keys"] != [c["key"] for c in data["cards"]]
            or data["facts"]
        ):
            raise ValueError("기존 평가의 공개 근거와 불일치")
    return {p["id"]: p["inputs"] for p in plans}


def replay(case, data, old, module, before):
    qid = case["id"]
    state.label = ("before/" if before else "after/") + qid
    state.outputs = []
    state.model = old["model"]
    question = case["turns"][-1]
    history = [{"role": "user", "content": t} for t in case["turns"][:-1]]
    cards = [Evidence(**c) for c in data["cards"]]
    shown = cards if before else module.applicable_cards(question, history, cards)
    refs = [c.key for c in shown for _ in c.sources]
    # 이전 실행에는 카드 ID만 보관했다. 편집 입력에는 이전 인용 순번이 전달되지 않는다.
    state.cached = (
        module.FurnitureReply(
            text=old["text"], citations=[refs.index(k) for k in old["cited"]]
        )
        if before
        else None
    )
    text, _ = module.compose(
        question,
        history,
        data["conditions"],
        cards,
        facts=data["facts"],
        seller_sources=[],
    )
    draft = state.outputs[0] if state.edited else state.outputs[-1]
    # 상담기가 인용 자료에 근거한 점검 문장을 앞에 붙일 수 있다. 인용은 선택된 원문에서 가져온다.
    final = next((r for r in state.outputs if r.text.strip() == text), None)
    if final is None:
        matches = [
            r
            for r in state.outputs
            if r.text.strip() and text.endswith(" " + r.text.strip())
        ]
        if len(matches) != 1:
            raise ValueError("최종 답변의 원문을 식별할 수 없습니다.")
        final = matches[0]

    def version(reply):
        return {
            "text": reply.text.strip(),
            "cited": list(dict.fromkeys(refs[i] for i in reply.citations)),
        }

    return {
        "id": qid,
        "model": state.model,
        "provided": [c.key for c in shown],
        "draft": version(draft),
        "final": {**version(final), "text": text},
        "edit_requested": state.edited,
    }


def generate(folder, plans_path, budget, before, module=generation):
    cases, old = dataset()
    plans = fixed_inputs(plans_path, old)
    path = folder / ("before.jsonl" if before else "after.jsonl")
    generate_batch(path, cases, plans, old, budget, before, module)


def generate_batch(path, cases, plans, old, budget, before=False, module=generation):
    done = {r["id"] for r in read(path)} if path.exists() else set()
    if not done <= cases.keys():
        raise ValueError("다른 재생 대상의 결과가 있습니다.")
    if not llm.enabled() or module.local_enabled():
        raise ValueError("평가에는 OpenAI 상담 설정이 필요합니다.")
    original = llm.generate

    def send(key, payload):
        response = budget.send(key, payload, state.label)
        if response["model"] != state.model:
            raise ValueError("기준 모델과 버전 불일치")
        return response

    def capture(schema, instructions, inputs, *, verbosity):
        state.edited = "draft" in inputs
        if state.cached is not None:
            reply, state.cached = state.cached, None
        else:
            reply = original(schema, instructions, inputs, verbosity=verbosity)
        state.outputs.append(reply)
        return reply

    with (
        patch.object(llm, "MODEL", MODEL),
        patch.object(llm, "request_openai", send),
        patch.object(llm, "generate", capture),
        path.open("a", encoding="utf-8") as out,
        ThreadPoolExecutor(max_workers=6) as pool,
    ):
        jobs = {
            pool.submit(replay, c, plans[k], old[k], module, before): k
            for k, c in cases.items()
            if k not in done
        }
        for job in as_completed(jobs):
            try:
                row = job.result()
            except llm.ModelError as error:
                print("재실행 필요", jobs[job], str(error), flush=True)
                continue
            out.write(dump(row))
            out.flush()
            done.add(row["id"])
            if len(done) % 10 == 0:
                print(len(done), "완료", budget.count, "회", flush=True)
    print("저장", len(done), "누적", budget.count, flush=True)


def pairs(folder, cases, old, *, after="after"):
    results = {k: {"id": k, "model": old[k]["model"]} for k in cases}
    for phase in ("before", "after"):
        rows = read(folder / ((after if phase == "after" else phase) + ".jsonl"))
        if len(rows) != len(cases) or {r["id"] for r in rows} != cases.keys():
            raise ValueError("재생 결과 중복 또는 누락")
        for row in rows:
            k = row.pop("id")
            if row.pop("model") != old[k]["model"] or not set(row["provided"]) <= set(
                old[k]["keys"]
            ):
                raise ValueError("모델 또는 근거 불일치")
            if phase == "before" and any(
                row["draft"][field] != old[k][field] for field in ("text", "cited")
            ):
                raise ValueError("기존 초안 불일치")
            results[k][phase] = row
    return results


def review(folder, budget, *, after="after"):
    cases, old = dataset()
    data = pairs(folder, cases, old, after=after)
    docs = judge.documents()
    path = folder / (after + "_" + judge.FURNITURE_VERSION + ".jsonl")
    done = {r["id"] for r in read(path)} if path.exists() else set()
    modes = [
        (side, step) for side in ("before", "after") for step in ("draft", "final")
    ]

    def grade(batch):
        k = batch[0]["id"]
        answers = {(k, m): data[k][m[0]][m[1]] for m in modes}
        grades = judge.assess(batch, answers, docs, budget, alternatives={k: modes})
        for g in grades:
            if g["judge"] != data[k]["model"]:
                raise ValueError("채점 모델 불일치")
            answers[k, g["mode"]].update(
                {key: g[key] for key in ("code", "why", "decision", "action", "risk")}
            )
        return data[k]

    groups = list(judge.groups([c for k, c in cases.items() if k not in done]))
    with (
        path.open("a", encoding="utf-8") as out,
        ThreadPoolExecutor(max_workers=4) as pool,
    ):
        for task in as_completed(
            [pool.submit(grade, g) for g in groups[: budget.limit - budget.count]]
        ):
            out.write(dump(task.result()))
            out.flush()
    print("저장", len(read(path)), "누적", budget.count)


def summarize(rows):
    cases, old = dataset()
    if Counter(r["id"] for r in rows) != Counter(cases.keys()):
        raise ValueError("비교 대상 누락 또는 중복")
    for r in rows:
        base = old[r["id"]]
        if r["model"] != base["model"] or any(
            r["before"]["draft"][field] != base[field] for field in ("text", "cited")
        ):
            raise ValueError("비교 기준 불일치")
        grades = {}
        for side in ("before", "after"):
            item = r[side]
            shown = set(item.get("retry_provided", item["provided"]))
            if not shown <= set(item["provided"]) <= set(base["keys"]):
                raise ValueError("검색 근거 불일치")
            for step in ("draft", "final"):
                ans = item[step]
                if (
                    not ans["text"].strip()
                    or not ans["why"].strip()
                    or not set(ans["cited"]) <= shown
                ):
                    raise ValueError("답변 또는 인용 불일치")
                code = judge.Grade(code=ans["code"], why=ans["why"]).code
                if grades.setdefault(ans["text"], code) != code:
                    raise ValueError("동일 문장 판정 불일치")
    for side in ("before", "after"):
        for step in ("draft", "final"):
            group = [(cases[r["id"]], r[side][step]) for r in rows]
            print(
                side,
                step,
                dict(Counter(a["code"] for c, a in group)),
                "후속 통과",
                sum(a["code"] == "pass" and len(c["turns"]) > 1 for c, a in group),
                "정답 인용",
                sum(bool(set(a["cited"]) & set(c["gold"])) for c, a in group),
                "평균 글자",
                round(mean(len(a["text"]) for c, a in group), 1),
            )
    changes = Counter(
        (r["before"]["final"]["code"] == "pass", r["after"]["final"]["code"] == "pass")
        for r in rows
    )
    print("개선", changes[False, True], "하락", changes[True, False])
    return changes


def main(module=generation):
    if len(sys.argv) == 1:
        summarize(read(HERE / "furniture_pairs.jsonl"))
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("plans", type=Path)
    parser.add_argument("phase", choices=["before", "after", "review"])
    parser.add_argument("--max-new", type=int, required=True)
    args = parser.parse_args()
    budget = Budget(args.folder, args.max_new)
    budget.limit = min(budget.limit, LIMIT)
    if budget.count >= budget.limit:
        raise ValueError("이전 호출 포함 한도 소진")
    if args.phase == "review":
        review(args.folder, budget)
        return
    before = args.phase == "before"
    if before == hasattr(module, "applicable_cards"):
        raise ValueError("수정 전후 모듈 확인 필요")
    generate(args.folder, args.plans, budget, before, module)


if __name__ == "__main__":
    main()
