"""V9 오답 유형의 대조 학습과 기존 과제 복습. 시험의 질문·답변은 학습에 쓰지 않는다."""

import random
import tempfile
from collections import Counter
from pathlib import Path

from checks import DATA, FOCUS, PAIRS, REPLAY, TOPICS, grade, nine, prior, v7, v8

# isort: split
import build_v9 as b
import offline

SEED = 20261222
ORDER = (*TOPICS, "performance", "performance", "reuse", "stock", "delivery")
# 학습·개발·시험에서 서로 다른 질문 어휘를 사용한다.
ASK = {
    "performance": (
        "이번 조건으로 나온 평균만 알려줘|옵션까지 똑같이 돌린 수치 있어?|지금 고른 해상도의 평균 프레임만 볼래",
        "요청 조건과 같은 기록만 평균을 말해 줘",
        "바꾼 조건에 딱 맞는 성능 기록이 있으면 평균만 부탁해",
    ),
    "reuse": (
        "쓰던 거랑 새로 살 거 다시 짚어 줘|어떤 걸 그대로 쓰기로 했지?|이제 교체할 거랑 유지할 거 구분해줘",
        "최종 결정에서 유지와 구매를 나눠 줘",
        "기존 물건과 살 물건을 뒤바꾸지 말고 둘 다 짚어줄래",
    ),
    "stock": (
        "수량 다 돼? 별도 견적 바뀐 합계도 줘|재고 충분한지랑 수정 총액 둘 다 알려줘|재고랑 다른 견적 새 금액 같이 부탁해",
        "전량 가능 여부에 별도 건의 수정 총액도 붙여 줘",
        "발주 수량을 채울 수 있는지 보고 다른 장바구니의 새 총액도 짚어 줘",
    ),
    "delivery": (
        "다 살 수 있어? 출고랑 도착은?|재고랑 보내는 날 받는 날 같이 알려줘|수량 충분해? 배송 일정도 부탁해",
        "전체 수량 재고 확인하고 발송과 수령일을 나눠 줘",
        "수량은 다 나오는지, 출발이랑 도착은 언제인지 각각 궁금해",
    ),
    "cart": (
        "다 넣은 합계랑 남거나 모자란 금액은?|바뀐 총액하고 한도 차이 부탁해",
        "추가분까지 총액과 한도 대비 차이를 계산해 줘",
        "모두 합한 값과 상한선까지 여유나 부족분을 원으로 짚어 줘",
    ),
    "correction": (
        "마지막으로 승인한 예산 하나만 줘|전 얘기 빼고 최종 한도만 말해 줘",
        "결재 끝난 한도 액수 하나만 다시 줘",
        "아까 안으로 돌아가지 말고 마지막에 확정한 상한만 불러 줘",
    ),
    "standard": (
        "메모리 세대만 맞아?|보드랑 램의 DDR만 비교해줘",
        "보드와 보유 램의 메모리 규격이 같은지 봐 줘",
        "끼울 수 있다는 보장은 빼고 양쪽 DDR 세대를 대조해 줄래",
    ),
    "needs": (
        "이제 빠진 정보 하나만 물어봐 줘|예산부터 순서대로 하나씩 질문해 줘",
        "비용 쪽에서 아직 안 정한 조건을 하나만 질문해 줘",
        "한도부터 보고 이미 정해진 건 건너뛰면서 한 가지만 물어봐 줘",
    ),
    "balance": (
        "소계하고 예산이 얼마나 차이나?|전체 금액이랑 남거나 부족한 돈 알려줘",
        "구성 소계에 한도 차이도 덧붙여 줘",
        "담긴 물건 가격을 합쳐서 예산에 비해 어느 쪽으로 얼마 차이야",
    ),
    "upgrade": (
        "성능을 높이고 싶어|남은 돈으로 성능을 올려보자|더 좋은 부품 후보 얼마까지 가능해?|잔액으로 한 단계 올리면 얼마짜리까지야",
        "교체할 때 기존 부품값까지 합치면 얼마 선까지 알아볼까",
        "다른 건 남겨 두고 이 부품만 상향하면 후보의 가격 상한이 얼마야",
    ),
}
PLACES = (
    "작업실",
    "개인 방송실",
    "교실",
    "연습실",
    "편집실",
    "사무실",
    "거실",
    "세미나실",
    "체험관",
    "동아리방",
    "연구실",
    "촬영장",
)
LEADS = (
    "",
    "아 맞다, ",
    "그럼 ",
    "짧게 부탁해. ",
    "간단하게 ",
    "지금 기준으로 ",
    "한 번 더, ",
    "최종 기준으로 ",
)


def performance(r, side):
    e = b.condition("performance", r, 0, [])
    settings = r.choice(["낮음", "보통", "높음", "최상"])
    asked = (e["game"], e["asked"], settings)
    screen = r.choice(b.prior.RES)
    mode = r.choice(["raw", "grounded"])
    record = list(asked)
    verified = True
    if side:
        mismatch = r.choice(["resolution"] * 4 + ["game", "settings", "verified"])
        if mismatch == "resolution":
            record[1] = r.choice([x for x in b.prior.RES if x != e["asked"]])
        elif mismatch == "game":
            record[0] = "가상 보드 게임"
        elif mismatch == "settings":
            record[2] = "최저"
        else:
            verified = False
    eligible = verified and tuple(record) == asked
    e["measured"] = record[1] if eligible or record[1] != asked[1] else None
    facts = f"요청 {' '.join(asked)} / 기록 {' '.join(record)} "
    facts += f"평균 {e['fps']} FPS" if verified else "검증 전, 수치 제공 불가"
    if mode == "grounded":
        facts += " / 조건 일치" if eligible else " / 요청 조건의 검증된 실측 없음"
    history = [
        f"{asked[0]}에서 {screen}도 고민 중이에요.",
        "어떤 기준으로 살펴볼까요?",
        f"최종은 {asked[1]}에 {settings} 옵션이에요.",
        "같은 설정의 자료를 확인할게요.",
    ]
    a = e["asked"]
    answer = (
        b.target("performance", e, r, "")
        if eligible
        else r.choice(
            [
                f"{a}의 해당 설정에서 확인된 실측 평균은 없어요.",
                f"요청하신 {a} 조건의 평균은 알 수 없어요.",
                f"{a}에서 같은 조건으로 측정한 자료가 없어요.",
            ]
        )
    )
    return e, history, facts, answer, mode


def scenario(k, seed, i, side, boards):
    r = random.Random(seed)
    ctx = b.prior.context(r)
    use = ctx["use"]
    if k == "performance":
        return performance(r, side)
    mode = "grounded"
    if k == "upgrade":
        role = r.choice(["GPU", "CPU"])
        current = r.randrange(15, 55) * 10000
        cap = r.randrange(155, 360) * 10000
        rest = r.randrange(40, 80) * 10000
        delta = r.randrange(1, 18) * 10000
        # 일반 한도와 별도로 GPU에만 상한이 있는 경우도 다룬다.
        limited = role == "GPU" and i % 2 == 0
        limit = current + (1 + side) * 20000 if limited else None
        if not limited:
            rest += side * delta
        total = b.ground.totals(cap, [(1, rest), (1, current)])
        left = total["remaining_krw"]
        available = min(current + left, limit or cap)
        e = dict(role=role, available=min(cap - rest, limit or cap))
        if available != e["available"]:
            raise ValueError("교체 한도 불일치")
        facts = f"한도 {cap:,}원 / 견적 {total['subtotal_krw']:,}원 / 현재 {role} {current:,}원 / 잔액 {left:,}원"
        if limit:
            facts += f" / 별도 GPU 한도 {limit:,}원"
        facts += f" / 교체 한도 {available:,}원 / 후보 미선택"
        history = [
            f"{use} 견적은 일단 다 골랐어.",
            "어떤 부품을 더 살펴볼까요?",
            f"{role}만 봐 줘. 다른 건 그대로야.",
            "현재 견적에서 해당 부품만 비교할게요.",
        ]
        answer = r.choice(
            [
                f"{role}는 {available:,}원 이내에서 호환되는 상향 후보를 비교할게요.",
                f"{role} 교체 후보는 최대 {available:,}원까지 살펴볼게요.",
            ]
        )
        return e, history, facts, answer, mode
    if k == "standard":
        doc = boards[i % len(boards)]
        e = dict(**doc, ram=9 - doc["board"] if side else doc["board"])
        history = [
            f"{doc['model']}에 보유한 DDR{e['ram']} 램을 쓰고 싶어요.",
            "개별 키트 인증과 세대 일치를 나눠서 볼게요.",
        ]
        verdict = "일치해요" if not side else "맞지 않아요"
        answer = f"보드는 DDR{e['board']}, 보유 램은 DDR{e['ram']}이라 세대가 {verdict}."
    elif k == "reuse":
        e = b.condition(k, r, 1, boards)
        a, c = e["keep"][0], e["buy"][0]
        if side:
            a, c = c, a
            e = dict(keep=[a], buy=[c])
        history = [
            f"{b.TOPIC(c)} 그대로 쓰려 했어요.",
            "그대로 진행할까요?",
            f"아뇨, 이제 {b.TOPIC(a)} 유지하고 {b.OBJ(c)} 사려고요.",
            "마지막 결정 기준으로 정리할게요.",
        ]
        answer = r.choice(
            [
                f"{b.TOPIC(a)} 재사용하고 {b.TOPIC(c)} 새로 구매해요.",
                f"{b.TOPIC(c)} 새로 구입하고 {b.TOPIC(a)} 그대로 쓰기로 하셨어요.",
            ]
        )
    elif k == "correction":
        a, c = r.sample(range(65, 530), 2)
        if side:
            a, c = c, a
        e = dict(amount=a, old=c)
        history = [
            f"{use}용으로 {c}만 원이면 될까?",
            "예산을 확정하셨나요?",
            f"{a}만 원으로 승인됐어. {c}만 원 안은 취소야.",
            "정정된 금액으로 볼게요.",
        ]
        answer = r.choice(
            [f"확정 예산은 {a}만 원이에요.", f"최종 한도는 {a}만 원입니다.", f"{a}만 원이에요."]
        )
    elif k == "needs":
        budget = r.randrange(70, 440) if side else None
        e = dict(budget=budget)
        history = [
            f"{use}에 쓸 거야. "
            + (f"{budget}만 원까지만 가능해." if budget else "비용은 아직 모르겠어."),
            "필수 조건부터 하나씩 확인할게요.",
        ]
        answer = r.choice(
            ["모니터도 포함할까요?", f"{budget}만 원에 모니터도 포함할까요?"]
            if budget
            else [
                "예산은 얼마인가요?",
                "예산은 어느 정도로 생각하세요?",
                "예산을 얼마로 잡으셨나요?",
            ]
        )
        return e, history, b.evidence(k, e, mode) + f" / 사용 목적 {use}", answer, mode
    elif k == "stock":
        e = b.condition(k, r, i, boards)
        other = b.condition("quote", r, i, boards)
        while other["part"] == e["part"]:
            other = b.condition("quote", r, i, boards)
        e["have"] = e["need"] + r.randrange(5) if side else r.randint(1, e["need"] - 1)
        e["also"] = other
        history = [
            f"{b.OBJ(e['part'])} {e['need']}개 살 수 있나 봐줘.",
            "다른 문의도 있으세요?",
            f"별도 견적의 {other['part']} 변경 후 총액도 궁금해요.",
            "두 건을 구분해서 볼게요.",
        ]
        info = b.evidence(k, e, mode) + " / 별도 건 " + b.evidence("quote", other, mode)
        result = "전량 구매 가능해요" if side else f"{e['need'] - e['have']}개가 부족해요"
        answer = f"재고가 {e['have']}개라 {result}. 별도 견적은 {other['before'] + other['delta']:,}원이에요."
        return e, history, info, answer, mode
    elif k == "delivery":
        e = b.condition(k, r, i, boards)
        e["day"] = r.choice(b.prior.DAYS) + "요일" if side else None
        history = b.dialogue(k, e, r, ctx)
        answer = b.target(k, e, r, use)
        if not side and i % 2:
            answer = answer.replace("출고 일정은 미정이고", "출고 일정은 등록되지 않았고")
    else:
        e = b.condition(k, r, i, boards)
        mode = "raw" if i % 3 == 0 else "grounded"
        if k == "balance":
            e["spent"] = e["limit"] + (1 if side else -1) * r.randint(1, 38)
        else:
            net = e["before"] + e["unit"] * e["qty"]
            e["budget"] = net + (1 if side else -1) * r.choice(
                [1, 10, 100, 5000, r.randrange(1, 170000)]
            )
        history = b.dialogue(k, e, r, ctx)
        answer = b.target(k, e, r, use)
    return e, history, b.evidence(k, e, mode), answer, mode


def focus(split, boards, excluded):
    rng = random.Random(f"{SEED}-{split}")
    train = split == "train"
    seen = set()
    questions = set()
    order = ORDER * (FOCUS // (2 * len(ORDER))) if train else TOPICS * PAIRS[split]
    counts = Counter()
    for k in order:
        i = counts[k]
        counts[k] += 1
        pair = f"v10-{split}-{k}-{i:04}"
        for _ in range(500):
            seed = rng.getrandbits(64)
            context = rng.choice(PLACES) + "에서 쓸 건데, "
            wording = ASK[k][("train", "dev", "test").index(split)]
            q = rng.choice(LEADS) + rng.choice(wording.split("|"))
            if not train:
                q = context + q.rstrip("?") + "?"
                if b.KEY(q) in questions:
                    continue
            elif rng.random() < 0.13:
                q = q.replace(" ", "")
            rows = []
            for n, side in enumerate(rng.sample([0, 1], 2)):
                e, h, info, answer, mode = scenario(k, seed, i, side, boards)
                if k == "needs" and not train:
                    # 평가에만 쓰는 용도는 상담 이력과 근거에 똑같이 적용한다.
                    use = b.prior.HELD[split][1][i % len(b.prior.HELD[split][1])]
                    h[0] = use + "에 쓸 거야. " + h[0].split("거야. ")[-1]
                    info = info.split(" / 사용 목적")[0] + " / 사용 목적 " + use
                if info in excluded or (*h, info, q) in seen:
                    break
                row = dict(
                    id=f"{pair}-{n}",
                    topic=k,
                    source="synthetic",
                    mode=mode,
                    history=h,
                    facts=info,
                    question=q,
                    pair=pair,
                )
                if "chunk" in e:
                    row["evidence_id"] = e["chunk"]
                result = grade(dict(topic=k, expected=e), answer)
                if not nine.passed(result):
                    raise ValueError((k, e, answer, result))
                row.update(dict(answer=answer) if train else dict(expected=e))
                rows.append(row)
            if len(rows) == 2:
                questions.add(b.KEY(q))
                for row in rows:
                    seen.add((*row["history"], row["facts"], q))
                    yield row
                break
        else:
            raise ValueError(("독립 대조쌍 부족", pair))


def build(out=DATA):
    if out.exists():
        raise FileExistsError(out)
    old = prior.inputs()
    docs = b.ground.offline_boards()
    if docs != v7.read(nine.DATA / "sources.json"):
        raise ValueError("카탈로그와 제조사 근거 재검토 필요")
    report = offline.run(model=False)
    if report["missed"] or report["matched"] != len(docs):
        raise ValueError("상담 검색 경로에서 SKU 대조 실패")
    data = {}
    reserved = set()
    for split, boards in [("test", docs[-8:]), ("dev", docs[-12:-8]), ("train", docs[:-12])]:
        if split == "train":
            reserved.update(x["facts"] for s in PAIRS for x in old[s])
        data[split] = list(focus(split, boards, reserved))
        if split != "train":
            reserved.update(x["facts"] for x in data[split])
    rng = random.Random(SEED)
    training = data["train"]
    used = {(*x["history"], x["facts"], x["question"]) for x in training}
    eligible = [
        x
        for x in old["train"]
        if (x["topic"] != "standard" or "evidence_id" in x)
        and x["facts"] not in reserved
        and (*x["history"], x["facts"], x["question"]) not in used
    ]
    for row in rng.sample(eligible, REPLAY):
        training.append(row | dict(id="v10-train-" + row["id"], replay_id=row["id"]))
    rng.shuffle(training)
    questions = {
        b.KEY(r["question"])
        for root in [v7.HERE.parent, v7.HERE, v8.DATA]
        for s in ("train", "dev", "test")
        for r in v7.build.load(root / (s + ".jsonl"))
    }
    questions.update(b.KEY(x["question"]) for rows in old.values() for x in rows)
    stats = dict(replay=REPLAY, focus=FOCUS, matched=report["matched"], seed=SEED)
    facts = set()
    chunks = set()
    for s, rows in data.items():
        new = {b.KEY(x["question"]) for x in rows if "replay_id" not in x}
        info = {x["facts"] for x in rows}
        ids = {x["evidence_id"] for x in rows if "evidence_id" in x}
        if new & questions or facts & info or chunks & ids:
            raise ValueError(
                ("분할 중복", s, list(new & questions)[:3], len(info & facts), len(ids & chunks))
            )
        questions.update(new)
        facts.update(info)
        chunks.update(ids)
        stats[s] = dict(
            rows=len(rows),
            topics=dict(Counter(x["topic"] for x in rows)),
            documents=len(ids),
            manufacturer_rows=sum("evidence_id" in x for x in rows),
        )
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        tmp = Path(folder) / "v10"
        tmp.mkdir()
        for split, rows in data.items():
            b.save(tmp / (split + ".jsonl"), rows)
        v7.write(tmp / "sources.json", docs)
        v7.write(tmp / "retrieval.json", report)
        stats["files"] = {p.name: v8.pc.digest(p) for p in sorted(tmp.iterdir())}
        v7.write(tmp / "audit.json", stats)
        tmp.rename(out)
    print(stats["train"])


if __name__ == "__main__":
    build()
