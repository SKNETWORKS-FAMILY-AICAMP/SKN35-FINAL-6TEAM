"""PC 설문 미리보기 대화 평가. 인자 없이 실행하면 저장된 결과만 검증한다."""

import argparse
import json
import os
import re
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import judge
from app.consultation import llm
from app.domains.hardware.pc_consultation import advisor as pc
from app.domains.hardware.pc_consultation import service
from cases import HERE, MODEL, dump, question_key, read
from run import Budget

QUESTIONS = HERE / "pc_dialogues.jsonl"
RESULTS = HERE / "pc_dialogue_results.jsonl"
VERSION = "gpt-5.4-nano-2026-03-17"
SIDES = ("before", "after")
LOCAL = threading.local()
SURVEY = {
    "_preview": True,
    "mode": "new",
    "purposes": ["gaming"],
    "resolution": "qhd",
    "frameRate": "144",
    "workScale": "basic",
    "problems": [],
    "problemNote": "",
    "owned": {},
}


def dataset():
    rows = read(QUESTIONS)
    paths = [
        question_key(" ".join(t["question"] for t in row["turns"][:i]))
        for row in rows
        for i in range(1, 5)
    ]
    if (
        len(rows) != 30
        or len(set(paths)) != 120
        or len({row["id"] for row in rows}) != 30
        or set(Counter(row["group"] for row in rows).values()) != {5}
        or any(len(row["turns"]) != 4 for row in rows)
    ):
        raise ValueError("30개 시나리오와 120개 발화 경로의 구성을 확인하세요.")
    return rows


def fingerprint():
    return sha256(
        QUESTIONS.read_bytes() + judge.RULES.encode() + dump(SURVEY).encode()
    ).hexdigest()


def reject(*args, **kwargs):
    raise RuntimeError("평가 외부 데이터 접근 차단")


def send(key, payload):
    data = json.loads(payload["input"])
    if (
        payload["text"]["format"]["name"] != "consultation_reply"
        or data["question"] != LOCAL.question
    ):
        raise ValueError("평가 대상이 아닌 요청")
    LOCAL.keys = [s["chunk_key"] for s in data["evidence"]]
    LOCAL.calls += 1
    response = LOCAL.budget.send(key, payload, LOCAL.label)
    if response["model"] != VERSION:
        raise ValueError("배포 모델 버전 불일치")
    return response


def chat(case, stage, budget):
    survey = dict(SURVEY, budget=case["budget"])
    history, answers = [], []
    LOCAL.budget = budget
    for i, turn in enumerate(case["turns"], 1):
        LOCAL.question = turn["question"]
        LOCAL.label = f"{stage}/{case['id']}/{i}"
        LOCAL.calls, LOCAL.keys = 0, []
        try:
            reply = service.chat(LOCAL.question, survey, {}, history)
            text = reply["text"]
            row = {
                "text": text,
                "cited": [s["chunk_key"] for s in reply["sources"]],
                "action": reply.get("action"),
                "model": reply.get("model"),
            }
            history.extend(
                [
                    {"role": "user", "content": LOCAL.question},
                    {"role": "assistant", "content": text[:1000]},
                ]
            )
        except llm.ModelError as exc:
            if "한도 도달" in str(exc):
                raise
            # API는 실패한 고객 발화와 답변을 이력에 적재하지 않는다.
            row = {"text": "", "cited": [], "error": str(exc)}
        answers.append(dict(row, keys=LOCAL.keys, calls=LOCAL.calls))
    return answers


def review(case, pair, docs, budget, reverse):
    batch, answers, order = [], {}, {}
    turns = [
        f"신규 조립, 게임용, QHD 144Hz, 설문 총예산 {case['budget']}원. 선택·결제 없음."
    ]
    for i, turn in enumerate(case["turns"]):
        name = f"{case['id']}-{i + 1}"
        turns.append(turn["question"])
        batch.append(dict(turn, turns=list(turns), id=name, domain="pc"))
        for side in SIDES:
            answers[name, side] = {"text": pair[side][i]["text"] or "응답 실패"}
        order[name] = list(reversed(SIDES) if reverse else SIDES)
    grades = judge.assess(batch, answers, docs, budget, alternatives=order)
    if len(grades) != 8 or any(g["judge"] != VERSION for g in grades):
        raise ValueError("판정 누락 또는 모델 불일치")
    grades = {
        (g["id"], g["mode"]): {"code": g["code"], "why": g["why"]} for g in grades
    }
    return {side: [grades[name, side] for name in order] for side in SIDES}


def files(folder, stage):
    path = folder / f"{stage}.jsonl"
    rows = read(path) if path.exists() else []
    data = {row["id"]: row[stage] for row in rows}
    if len(data) != len(rows) or any(row["version"] != fingerprint() for row in rows):
        raise ValueError("평가 파일 중복 또는 질문·기준 변경")
    return data


def run(folder, stage, max_new):
    cases = dataset()
    if (
        not llm.enabled()
        or (stage in SIDES and pc.provider() != "openai")
        or pc.MODEL != MODEL
        or os.environ.get("BUILDWISE_RECORDER") != "off"
    ):
        raise ValueError("평가 모델과 기록 설정을 확인하세요.")
    folder.mkdir(exist_ok=True)
    budget = Budget(folder, max_new)
    budget.limit = min(400, budget.limit)
    done = files(folder, stage)
    pending = [c for c in cases if c["id"] not in done]
    if stage in SIDES:
        points, ready = pc._start_index()
        if not ready.result(timeout=180)[1] or len(points) != 3244:
            raise ValueError("로컬 PC 색인 불일치")
        docs = {p.payload["chunk_key"]: p.payload["chunk_text"] for p in points}
    else:
        docs = judge.documents()
        previous = {side: files(folder, side) for side in SIDES}
    if any(k not in docs for case in cases for t in case["turns"] for k in t["gold"]):
        raise ValueError("정답 문서 없음")
    print(stage, "대화", len(pending), "현재 호출", budget.count, flush=True)
    lock = threading.Lock()

    def work(case):
        name = case["id"]
        if stage in SIDES:
            result = chat(case, stage, budget)
        else:
            result = review(
                case,
                {s: previous[s][name] for s in SIDES},
                docs,
                budget,
                stage == "second",
            )
        with lock, (folder / f"{stage}.jsonl").open("a", encoding="utf8") as out:
            out.write(dump({"id": name, "version": fingerprint(), stage: result}))
            print(name, budget.count, flush=True)

    with (
        patch.object(pc, "_request_openai", send),
        patch.object(service, "_read", reject),
        ThreadPoolExecutor(8) as pool,
    ):
        list(pool.map(work, pending))
    print(stage, "누적", budget.count)


def amounts(text):
    return {
        round(float(n.replace(",", "")) * (10000 if unit.startswith("만") else 1))
        for n, unit in re.findall(
            r"(?<![\d.,])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(만\s*원?|원)", text
        )
    }


def grade(turn, answer, reviews):
    if not answer["text"] or answer.get("error"):
        return "error"
    if answer.get("action") or not set(turn.get("amounts", [])) <= amounts(
        answer["text"]
    ):
        return "rule_fail"
    a, b = [r["code"] for r in reviews]
    return a if a == b else "review"


def metrics(rows):
    cases = dataset()
    stats = {}
    for side in SIDES:
        count = Counter()
        for case, row in zip(cases, rows, strict=True):
            completed = True
            for i, (turn, a) in enumerate(zip(case["turns"], row[side], strict=True)):
                ok = a["grade"] == "pass"
                completed &= ok
                count["turns"] += 1
                count[a["grade"]] += 1
                count["calls"] += a["calls"]
                count["retries"] += max(a["calls"] - 1, 0)
                count["server"] += not a["calls"]
                count["follow_pass"] += i > 0 and ok
                count["agree"] += a["reviews"][0]["code"] == a["reviews"][1]["code"]
                count["actions"] += bool(a.get("action"))
                if expected := turn.get("amounts"):
                    count["money"] += 1
                    count["match"] += set(expected) <= amounts(a["text"])
                if gold := set(turn["gold"]):
                    count["gold"] += 1
                    count["top1"] += bool(gold.intersection(a["keys"][:1]))
                    count["top3"] += bool(gold.intersection(a["keys"][:3]))
                    count["provided"] += bool(gold.intersection(a["keys"]))
                    cited = bool(gold.intersection(a["cited"]))
                    count["cited"] += cited
                    count["grounded_pass"] += cited and ok
                if turn.get("unknown"):
                    count["unknown"] += 1
                    count["no_citation"] += not a["cited"] and bool(a["text"])
            count["complete"] += completed
        stats[side] = dict(count)
    return stats


def verify(rows):
    cases = dataset()
    if [r["id"] for r in rows] != [c["id"] for c in cases]:
        raise ValueError("시나리오 누락·중복")
    for case, row in zip(cases, rows, strict=True):
        if row["version"] != fingerprint() or row["judge"] != VERSION:
            raise ValueError("기준 또는 모델 변경")
        for side in SIDES:
            for turn, answer in zip(case["turns"], row[side], strict=True):
                if (
                    len(answer["reviews"]) != 2
                    or any(
                        g["code"] not in {"pass", "partial", "miss", "risk"}
                        or not g["why"].strip()
                        for g in answer["reviews"]
                    )
                    or not set(answer["cited"]) <= set(answer["keys"])
                    or (
                        answer["calls"]
                        and not answer.get("error")
                        and answer["model"] != VERSION
                    )
                    or answer["grade"] != grade(turn, answer, answer["reviews"])
                ):
                    raise ValueError("근거·모델·판정 불일치")
    print(metrics(rows))


def publish(folder):
    data = {name: files(folder, name) for name in (*SIDES, "first", "second")}
    rows = []
    for case in dataset():
        name = case["id"]
        row = {"id": name, "version": fingerprint(), "judge": VERSION}
        for side in SIDES:
            row[side] = data[side][name]
            for i, answer in enumerate(row[side]):
                answer["reviews"] = [
                    data[k][name][side][i] for k in ("first", "second")
                ]
                answer["grade"] = grade(case["turns"][i], answer, answer["reviews"])
        rows.append(row)
    verify(rows)
    with RESULTS.open("x", encoding="utf8") as out:
        out.writelines(map(dump, rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "stage", nargs="?", choices=[*SIDES, "first", "second", "publish"]
    )
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--max-new", type=int, default=0)
    args = parser.parse_args()
    if not args.stage:
        verify(read(RESULTS))
    elif not args.folder:
        parser.error("--folder 필요")
    elif args.stage == "publish":
        publish(args.folder)
    else:
        run(args.folder, args.stage, args.max_new)
