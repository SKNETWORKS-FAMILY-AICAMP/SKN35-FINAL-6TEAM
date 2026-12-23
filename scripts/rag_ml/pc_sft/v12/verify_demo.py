"""회수한 V12 답변과 가격·수량을 서버가 계산한 결과를 같은 채점기로 비교한다."""

import re

from assessment import DATA, FINAL, nine, pc, score, ten, v7, v8

# isort: split
import server

RESULTS = v8.ROOT / "reply-v12"


def calculated(topic, facts):
    """동결 시험에 쓰인 원시 가격·수량 형식만 읽는다. 고객 발화용 파서가 아니다."""
    text = facts.replace(",", "")

    def amount(pattern):
        match = re.search(pattern, text)
        if not match:
            raise ValueError(f"{topic} 계산 입력 누락")
        return int(match[1])

    if topic == "balance":
        fields = {
            "limit": amount(r"결재 가능액 (\d+)만 원"),
            "spent": amount(r"결제할 돈 (\d+)만 원"),
        }
    elif topic == "cart":
        fields = {
            "unit": amount(r"한 개당 (\d+)원"),
            "qty": amount(r"× (\d+)개"),
            "before": amount(r"전표 합 (\d+)원"),
            "budget": amount(r"최대 (\d+)원"),
        }
    elif topic == "upgrade":
        role = re.search(r"교체 대상 (GPU|CPU) 가격", text)
        if not role:
            raise ValueError("교체 부품 누락")
        fields = {
            "role": role[1],
            "current": amount(r"가격 (\d+)원"),
            "rest": amount(r"고정 비용 (\d+)원"),
            "budget": amount(r"전체 허용액 (\d+)원"),
            "limit": amount(r"별도로 (\d+)원 이하") if "별도로" in text else None,
        }
    elif topic == "either":
        total = amount(r"조립비 포함 (\d+)원")
        budget = amount(r"결재 상한 (\d+)원")
        gpu, cpu = amount(r"그래픽카드 (\d+)원"), amount(r"프로세서 (\d+)원")
        if gpu + cpu > total:
            raise ValueError("부품 금액이 견적 합계를 초과함")
        g = server.upgrade(budget, total - gpu, gpu, None)
        c = server.upgrade(budget, total - cpu, cpu, None)
        return f"하나만 바꾸면 GPU는 최대 {g:,}원, CPU는 최대 {c:,}원까지 비교할 수 있어요."
    else:
        raise ValueError("계산 대상이 아닌 문항")
    return server.render(topic, fields)


def compare(split, rows, grader, focus):
    path = RESULTS / f"{split}-{FINAL}.json"
    if pc.digest(path) != v7.read(RESULTS / "prediction-files.json")[path.name]:
        raise ValueError("회수한 답변이 변경됨")
    predictions = v7.read(path)
    before = grader(rows, predictions)
    if before != v7.read(RESULTS / f"{split}-comparison.json")["results"][FINAL]:
        raise ValueError("원본 재채점 불일치")
    revised = []
    for row, pred in zip(rows, predictions, strict=True):
        topic = row["topic"]
        if split == "v9" and topic in ("balance", "cart"):
            answer = server.render(topic, server.snapshot(split, topic, row["facts"]))
        elif split == "test12" and topic in ("balance", "cart", "upgrade", "either"):
            answer = calculated(topic, row["facts"])
        else:
            revised.append(pred)
            continue
        revised.append({"id": row["id"], "answer": answer})
    after = grader(rows, revised)
    changes = ten.changes(before, after)
    if changes["regressed"]:
        raise ValueError(("기존 정답 손실", changes["regressed"]))
    passed = {x["id"] for x in after["details"] if nine.passed(x)}
    print(
        f"{split} · {len(rows):,}건 중 V12 {before['passed']}건 → 계산 병행 {after['passed']}건"
    )
    print(f"집중 문항 {len(focus & passed)}/{len(focus)}건 통과 · 기존 정답 손실 없음")
    if split == "test12":
        for row, pred, new in zip(rows, predictions, revised, strict=True):
            if row["id"] in focus:
                print(
                    row["question"],
                    row["facts"],
                    "V12  " + pred["answer"],
                    "계산  " + new["answer"],
                    sep="\n",
                )


if __name__ == "__main__":
    print("저장된 V12 답변 재채점 · 문항 유형을 제공한 계산 비교 · 새 추론 없음")
    focus = set(v7.read(DATA / "regressions-74.json")["groups"]["regressed"])
    compare("v9", ten.exams()["v9"], nine.summarize, focus)
    rows = v7.build.load(DATA / "test.jsonl")
    questions = {
        "gpu성능을 높이고 싶어",
        "90만원이 남았으니까 gpu나 cpu성능을 올려보자",
    }
    compare(
        "test12", rows, score, {x["id"] for x in rows if x["question"] in questions}
    )
