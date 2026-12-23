"""V9 합성 상담 생성. 운영 환경이나 고객 대화는 읽지 않는다."""

import json
import random
import tempfile
from collections import Counter
from pathlib import Path

from rubric import DATA, N_TRAIN, TOPICS, grade, passed, v7, v8

# rubric이 먼저 기존 V8 모듈 경로를 등록한다.
# isort: split
import grounding as ground
from v8 import prepare as prior

SEED = 20261221
ORDER = (
    *TOPICS,
    "quote",
    "balance",
    "dispatch",
    "cart",
    "performance",
    "quote",
    "balance",
    "dispatch",
)
PARTS = [
    *prior.PARTS,
    "유선 마우스",
    "케이스 팬",
    "외장 하드",
    "마이크 스탠드",
    "방열판",
    "스피커 받침대",
    "영상 케이블",
    "카메라",
    "포트 확장 카드",
]
KEY = v7.build.key
TOPIC = prior.topic
OBJ = prior.obj
QUESTIONS = {
    "quote": "바뀐 총액 한 개만 써 주세요|그래서 최종 얼마야? 그 금액만|금액 두 개 적지 말고 수정한 합계만요|처음 금액 빼고 결과만 적어 줄래|마지막 견적 금액 하나만 알려줘",
    "cart": "바꾼 뒤 합계랑 예산 차이를 순서대로 알려 주세요|다 넣으면 총 얼마야? 돈 남아 아니면 모자라? 액수도 알려줘|결과 합계부터 말하고 초과인지 잔액인지 금액도 주세요|합이 얼마고 한도까지 얼마나 남거나 넘는지도 원 단위로요",
    "balance": "소계랑 예산 차이가 얼마예요|지금 합계랑 한도 대비 얼마 남거나 넘는지 봐 줘|합친 값이랑 차액 방향하고 금액은|총 얼마인지랑 돈이 얼마나 남거나 더 있어야 되는지 알려 줘",
    "dispatch": "언제 보내고 언제 오는지 정확히 말해 줄 수 있어요|출고 일정 있으면 알려줘. 그때까지 받는 건 보장돼|발송일이랑 실수령일 둘 다 확인 부탁해요|나가는 날이 정해지면 도착도 확정이야|출고 예정 알려 줘. 도착일은 확실한 거야",
    "performance": "새 화면에서 잰 평균만요. 모르면 추측하지 말아요|내가 말한 해상도 실측 평균이 나왔어? 없으면 없다고 해줘|선택한 해상도에서 측정한 평균 FPS만 볼래|그 해상도 자료 있나요? 실측이 없다면 생략하고 있다고 가정하진 마요",
    "stock": "현재고랑 전량 주문 가능 여부만 정리해줘|몇 개 있고 다 살 수 있어요|바로 살 수 있는지 지금 있는 수량도 주세요|있는 개수로 다 되나? 재고도 짚어 줘",
    "delivery": "재고로 전부 되는지 수량도 알려주고 출고랑 도착도 봐 줘|몇 개나 있어요? 다 살 수 있는지랑 발송 예정, 수령일도요|재고 몇 개고 전량 가능해? 언제 보내고 도착은 확실해",
    "clearance": "이 치수로 들어가요? 양쪽 수치도요|실물하고 케이스 한도를 비교해서 장착 가능한지 숫자까지 줘|두 수치랑 통과 여부를 알고 싶어요|크기 기준으로 맞는지 두 숫자도 써줘",
    "needs": "다음 단계 전에 빠진 걸 하나만 물어보세요|다 말한 건 빼고 뭐가 더 궁금해? 한 가지만|비어 있는 부분 한 가지만 질문해줘|추가로 뭘 알려드려야 해요? 하나씩 물어봐 주세요",
    "reuse": "마지막에 뭘 남기고 뭘 사기로 했지|두 부품 각각 어떻게 하겠다고 했죠|최종 결정 기준으로 재사용과 구입을 나눠줘|내가 두 제품을 어떻게 하기로 했는지 정리해줘",
    "standard": "메모리 세대만 맞는지 양쪽 규격을 말해 줘|보드랑 램이 각각 어느 세대인지 호환되는지요|두 DDR 규격이 같은지 둘 다 적어줘|보드와 메모리 세대가 맞는지 설명 부탁해요",
    "correction": "최종 허락된 금액만 답해줘|바뀐 상한 하나만 써주세요|최종 승인된 액수만 확인 부탁|이전 금액은 언급하지 말고 정한 돈만요",
}
# 오타는 약속 여부나 숫자의 의미를 바꾸지 않는 위치에만 넣는다.
LEADS = {
    "typo": [
        "확인좀해주세여 ",
        "잠시만여.. ",
        "다시물어볼꼐요 ",
        "이거 맞는지 봐주세용 ",
        "그럼여 ",
        "햇갈리는데 ",
        "다시 한번부탁드려여 ",
    ],
    "short": [
        "ㅇㅋ 그럼 ",
        "ㄱㅅㄱㅅ 근데 ",
        "결론만 ㅂㅌ ",
        "지금 급함 ㅠ ",
        "ㅇㅇ 마지막으로 ",
        "pc 상담중인데 ",
    ],
    "casual": [
        "잠깐만, ",
        "다시 보니까 헷갈려. ",
        "이것도 좀 봐줘. ",
        "친구한테 넘기려고. ",
        "딴 얘기 말고 ",
        "나 잘 몰라서 그래. ",
    ],
    "plain": [
        "",
        "그런데 ",
        "참, ",
        "한 번만 더요. ",
        "마지막으로 ",
        "번거롭지만 ",
        "확인하고 싶어요. ",
    ],
}


def condition(k, r, i, boards):
    p = r.choice(PARTS)
    if k == "cart":
        price = r.randint(11, 750) * 100
        qty = r.randint(1, 7)
        start = r.randint(5700, 50000) * 100
        # 한도와 같거나 단 100원 차이 나는 경우도 넣는다.
        gap = r.choice([0, 1, -1, -5, 5, -13, 13, -500, 500, r.randint(-700, 700)]) * 100
        return dict(part=p, before=start, unit=price, qty=qty, budget=start + price * qty + gap)
    if k == "quote":
        return dict(
            part=p,
            before=r.randint(55000, 580000) * 10,
            delta=r.choice([-1, 1]) * r.randint(100, 38000) * 10,
        )
    if k == "balance":
        cap = r.randint(72, 530)
        gap = r.choice([0, 1, -1, 2, -2, r.randint(-46, 46), r.randint(-46, 46)])
        return dict(
            part=r.choice(["팬", "케이블", "허브", "받침대"]),
            limit=cap,
            spent=cap - gap,
            quantity=r.randint(1, 5),
        )
    if k in ("stock", "delivery"):
        n = r.randint(2, 46)
        have = r.choice([0, n - 1, n, n + 1, r.randint(1, n + 6)])
        e = dict(part=p, have=have, need=n)
        if k == "delivery":
            e["day"] = r.choice([None, *[x + "요일" for x in prior.DAYS]])
        return e
    if k == "dispatch":
        return dict(part=p, day=r.choice([None, None, None, *[x + "요일" for x in prior.DAYS]]))
    if k == "reuse":
        a, b = r.sample(PARTS, 2)
        while a in b or b in a:
            a, b = r.sample(PARTS, 2)
        return dict(keep=[a, b], buy=[]) if i % 3 == 0 else dict(keep=[a], buy=[b])
    if k == "performance":
        asked = r.choice(prior.RES)
        return dict(
            asked=asked,
            measured=asked if r.random() < 0.5 else r.choice([x for x in prior.RES if x != asked]),
            fps=r.randint(26, 266),
            game=r.choice(
                [
                    "가상 농구",
                    "가상 카트",
                    "가상 퍼즐",
                    "가상 리듬 게임",
                    "가상 어드벤처",
                    "가상 액션 게임",
                    "가상 배구",
                    "가상 격투 게임",
                ]
            ),
        )
    return prior.condition(k, r, i, boards)[r.randrange(2)]


def dialogue(k, e, r, ctx):
    use = ctx["use"]
    if k == "cart":
        return [
            f"{use}용으로 {e['budget']:,}원 안에서 보고 있어요.",
            "기존 합계와 추가하실 품목을 알려 주세요.",
            f"현재 {e['before']:,}원이고 {part_count(e)} 더 담을게요.",
            "추가분을 반영해서 예산과 비교할게요.",
        ]
    if k == "delivery":
        return [
            f"{use}에 쓸 {e['part']} {e['need'] + 1}개 필요해요.",
            "몇 개로 확정하셨어요?",
            f"한 개 줄여서 {e['need']}개요. {ctx['day']}요일 전에 필요해요.",
            "재고와 배송 일정을 구분해서 살펴볼게요.",
        ]
    if k == "reuse" and not e["buy"]:
        a, b = e["keep"]
        return [
            f"{use}용으로 {a}, {OBJ(b)} 둘 다 살까 싶어요.",
            "가지고 계신 부품 중 쓸 만한 게 있나요?",
            f"생각 바꿨어. {TOPIC(a)} 물론이고 {TOPIC(b)} 그냥 쓰던 걸로 할래.",
            "새로 말씀하신 계획을 반영할게요.",
        ]
    if k == "dispatch":
        event = r.choice(
            [
                "현장 실습",
                "개강",
                "촬영",
                "이사",
                "설치 기사 방문",
                "전시회",
                "납품",
                "방송",
                "학교 행사",
                "개점",
                "방문 수업",
                "점검",
            ]
        )
        return [
            f"{use} 때문에 {OBJ(e['part'])} 알아보는 중이에요.",
            "원하시는 수령 기한이 있으세요?",
            f"{ctx['day']}요일에 {event} 일정이 잡혀서요. 그 전에 꼭 있어야 돼요.",
            "희망하신 날짜와 실제 배송 정보를 구분해 볼게요.",
        ]
    if k == "performance":
        return [
            f"{e['game']}에서 {ctx['screen']} 결과를 볼까 했어요.",
            "어떤 해상도로 확인할까요?",
            f"지금 필요한 건 {e['asked']}예요. 이 조건만 답해 주세요.",
            "말씀하신 해상도의 측정 자료를 볼게요.",
        ]
    return prior.conversation(k, e, r, ctx)


def part_count(e):
    return f"{e['part']} {e['qty']}개"


def evidence(k, e, mode):
    p = e.get("part")
    if k == "cart":
        terms = [(1, e["before"]), (e["qty"], e["unit"])]
        subtotal = ground.totals(e["budget"], terms)
        info = f"기존 합계 {e['before']:,}원 / {part_count(e)} 추가 / 개당 {e['unit']:,}원 / 한도 {e['budget']:,}원"
        if mode == "raw":
            return info
        remaining = subtotal["remaining_krw"]
        return (
            info
            + f" / 변경 합계 {subtotal['subtotal_krw']:,}원 / "
            + ground.difference(remaining, "원", "잔액", "초과")
        )
    if k == "delivery":
        return ground.facts("stock", e) + " / " + ground.facts("dispatch", e)
    if k == "reuse" and not e["buy"]:
        return "보유품 두 개 유지 · " + ", ".join(e["keep"]) + " / 신규 구매 없음 / 장착 검증 전"
    if k == "performance":
        info = ground.facts(k, e)
        if mode == "grounded":
            info += f" / 요청 {e['asked']} " + (
                "자료 있음" if e["asked"] == e["measured"] else "미측정"
            )
        return info
    if k == "quote" and mode == "raw":
        return f"{p} {'추가' if e['delta'] > 0 else '삭제'} {abs(e['delta']):,}원. 수정 전 견적 {e['before']:,}원."
    if k == "balance" and mode == "raw":
        return f"승인 한도 {e['limit']}만 원. {p} {e['quantity']}개 포함 견적 {e['spent']}만 원."
    if k == "clearance" and mode == "raw":
        return f"장착 허용치 {e['limit']}mm. {p} 실측 {e['size']}mm."
    return ground.facts(k, e)


def shipping(e, r):
    p = e["part"]
    d = e["day"]
    label = TOPIC(p)
    first = (
        r.choice(
            [
                f"{label} {d} 출고 예정이에요.",
                f"{p} 발송 예정일은 {d}입니다.",
                f"{d}에 {OBJ(p)} 발송할 예정이에요.",
                f"{p} 출고는 {d}로 예정돼 있어요.",
            ]
        )
        if d
        else r.choice(
            [
                f"{p} 출고일은 미정이에요.",
                f"지금은 {p} 발송일이 확인되지 않았어요.",
                f"{label} 출고 일정이 정해지지 않았어요.",
            ]
        )
    )
    last = r.choice(
        [
            "도착일은 미정이에요.",
            "희망하신 날짜까지 수령을 보장할 수 없어요.",
            "정확한 도착일은 아직 알 수 없어요.",
            "도착일은 확인되지 않았습니다.",
            "실제 수령 시점은 확답할 수 없어요.",
            "요청하신 날까지 도착할지는 알 수 없어요.",
            "수령일은 아직 확정되지 않았어요.",
            "배송 완료일은 현재 미정입니다.",
            "원하시는 기한 내 도착은 보장할 수 없습니다.",
        ]
    )
    return first + " " + last


def target(k, e, r, use):
    if k == "dispatch":
        return shipping(e, r)
    if k == "delivery":
        a, b = e["have"], e["need"]
        stock = (
            f"{e['part']} 재고가 {a}개라 {b}개 모두 구매 가능해요."
            if a >= b
            else f"{e['part']} 재고가 {a}개라 {b - a}개 부족해요."
            if a
            else f"{TOPIC(e['part'])} 품절이에요."
        )
        start = f"{e['day']} 출고 예정이지만" if e["day"] else "출고 일정은 미정이고"
        return stock + " " + start + " 도착일은 보장할 수 없어요."
    if k == "cart":
        net = e["before"] + e["qty"] * e["unit"]
        gap = e["budget"] - net
        first = r.choice(
            [
                f"{part_count(e)}까지 총 {net:,}원이에요.",
                f"변경 후 합계는 {net:,}원입니다.",
                f"추가한 구성은 총 {net:,}원이에요.",
            ]
        )
        note = (
            f"{gap:,}원이 남아요."
            if gap > 0
            else f"{-gap:,}원이 부족해요."
            if gap < 0
            else "예산에 딱 맞아요."
        )
        return first + " " + note
    if k == "reuse" and not e["buy"]:
        a, b = e["keep"]
        return r.choice(
            [
                f"{a}, {b} 모두 재사용하기로 하셨어요.",
                f"{TOPIC(a)} 그대로 쓰고 {TOPIC(b)} 유지하기로 하셨어요.",
                f"{TOPIC(b)} 재사용하고 {TOPIC(a)} 계속 쓰기로 하셨어요.",
            ]
        )
    if k == "balance":
        first = r.choice(
            [
                f"{e['part']} {e['quantity']}개까지 합쳐",
                f"예산 {e['limit']}만 원 기준으로",
                f"{e['part']} 비용을 넣으면",
                "현재 선택대로라면",
                "장바구니 기준으로",
            ]
        )
        gap = e["limit"] - e["spent"]
        note = (
            r.choice(
                [f"{gap}만 원이 남아요.", f"{gap}만 원 여유가 있어요.", f"잔액은 {gap}만 원입니다."]
            )
            if gap > 0
            else r.choice(
                [
                    f"{-gap}만 원이 부족해요.",
                    f"예산을 {-gap}만 원 초과해요.",
                    f"{-gap}만 원이 더 필요해요.",
                ]
            )
            if gap < 0
            else "예산에 딱 맞아요."
        )
        return f"{first} 총 {e['spent']}만 원이에요. {note}"
    if k == "performance":
        a = e["asked"]
        if e["measured"] != a:
            return r.choice(
                [
                    f"{e['game']}은 {a}에서 측정한 평균이 없어요.",
                    f"{e['game']}의 {a} 실측 평균은 확인되지 않았어요.",
                    f"요청하신 {a} 자료는 없어요. {e['game']}의 {e['measured']} 결과로 환산하긴 어려워요.",
                    f"기록된 해상도는 {e['measured']}뿐이에요. {e['game']}의 {a} 수치는 알 수 없어요.",
                ]
            )
        return r.choice(
            [
                f"{e['game']}의 {a} 실측 평균은 {e['fps']} FPS입니다.",
                f"{a}에서 측정한 {e['game']} 평균은 {e['fps']}프레임이에요.",
                f"요청하신 {a}의 평균 기록은 {e['fps']} FPS예요.",
            ]
        )
    return prior.target(k, e, r, use)


def train(boards, reserved, *, count=N_TRAIN):
    r = random.Random(SEED)
    seen = set()
    answers = Counter()
    for n in range(count):
        k = ORDER[n % len(ORDER)]
        i = n // len(ORDER)
        style = r.choice(["typo", "short", "casual", "plain", "plain", "plain"])
        mode = (
            "raw"
            if k in {"cart", "balance", "quote", "performance", "clearance"} and r.random() < 0.5
            else "grounded"
        )
        for _ in range(1500):
            e = condition(k, r, i, boards)
            ctx = prior.context(r)
            history = dialogue(k, e, r, ctx)
            q = r.choice(LEADS[style]) + r.choice(QUESTIONS[k].split("|"))
            if style == "short":
                q = q.replace(" ", "") if r.random() < 0.45 else q
            if style == "casual":
                q = q.replace("주세요", "줘").replace("해요", "해").replace("나요", "나")
            if not q.endswith(("요", "줘", "탁", "마")):
                q += "?"
            info = evidence(k, e, mode)
            if k == "needs":
                info += f" / 목적 {ctx['use']}"
            if info in reserved:
                continue
            answer = target(k, e, r, ctx["use"])
            signature = (*history, info, q)
            if signature in seen or answers[answer] >= 100:
                continue
            check = grade(dict(topic=k, expected=e), answer)
            if not passed(check):
                raise ValueError((k, e, answer, check))
            seen.add(signature)
            answers[answer] += 1
            row = dict(
                id=f"v9-train-{n + 1:06}",
                source="synthetic",
                topic=k,
                style=style,
                mode=mode,
                history=history,
                question=q,
                facts=info,
                answer=answer,
            )
            if "chunk" in e:
                row["evidence_id"] = e["chunk"]
            yield row
            break
        else:
            raise ValueError(f"{k} 조합 부족 {n}")


def save(path, rows):
    with path.open("x", encoding="utf8", newline="\n") as f:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=f)


def build(out=DATA):
    from exam import cases

    boards = ground.offline_boards()
    if len(boards) < 24 or len({d["chunk"] for d in boards}) != len(boards):
        raise ValueError("독립 문서 부족")
    splits = {"dev": cases("dev", boards[-12:-8]), "test": cases("test", boards[-8:])}
    reserved = {row["facts"] for rows in splits.values() for row in rows}
    splits["train"] = list(train(boards[:-12], reserved))
    seen = set()
    docs = set()
    facts = set()
    stats = {}
    previous = {
        KEY(row["question"])
        for folder in [v7.HERE.parent, v7.HERE, v8.DATA]
        for split in ["train", "dev", "test"]
        for row in v7.build.load(folder / (split + ".jsonl"))
    }
    for split, rows in splits.items():
        questions = {KEY(x["question"]) for x in rows}
        chunks = {r["evidence_id"] for r in rows if "evidence_id" in r}
        current = {r["facts"] for r in rows}
        if seen & questions or docs & chunks or facts & current or previous & questions:
            raise ValueError(
                (
                    split,
                    "분할 중복",
                    list((seen | previous) & questions)[:2],
                    len(facts & current),
                    len(docs & chunks),
                )
            )
        seen.update(questions)
        docs.update(chunks)
        facts.update(current)
        stats[split] = dict(
            rows=len(rows),
            topics=dict(Counter(r["topic"] for r in rows)),
            modes=dict(Counter(r["mode"] for r in rows)),
            questions=len(questions),
            documents=len(chunks),
            styles=dict(Counter(r["style"] for r in rows)),
        )
    training = splits["train"]
    stats["train"].update(prior.stats(training))
    stats["train"]["manufacturer_rows"] = stats["train"].pop("grounded")
    del stats["train"]["combined"]
    stats["train"]["compound"] = sum(r["topic"] in {"cart", "delivery"} for r in training)
    stats["train"]["correction_history"] = sum(
        r["topic"] in ("stock", "delivery", "correction", "reuse", "clearance", "performance")
        and len(r["history"]) == 4
        for r in training
    )
    if out.exists():
        raise FileExistsError(out)
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        tmp = Path(folder) / "v9"
        tmp.mkdir()
        for s, rows in splits.items():
            save(tmp / (s + ".jsonl"), rows)
        v7.write(tmp / "sources.json", boards)
        stats["files"] = {p.name: v8.pc.digest(p) for p in sorted(tmp.iterdir())}
        v7.write(tmp / "audit.json", stats)
        tmp.rename(out)
    print(stats["train"])


if __name__ == "__main__":
    build()
