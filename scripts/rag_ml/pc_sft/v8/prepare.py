"""가상 상담과 검토된 규격으로 크기별 중첩 학습 세트 및 독립 비교 문항을 만든다."""

import json
import random
from collections import Counter

from grounding import facts, offline_boards
from score import DATA, TOPICS, grade, passed, replay, v7

PARTS = [
    *v7.build.PARTS,
    "헤드셋",
    "스피커",
    "웹캠",
    "캡처보드",
    "사운드바",
    "외장 SSD",
    "무선 공유기",
    "마이크",
]
USES = v7.build.USES
DAYS = list("월화수목금토")
RES = ["FHD", "QHD", "4K"]
SIZES = (3000, 10000, 30000)
SEED = "buildwise-pc-v8"
# 학습에 없는 품목과 업무 환경에서 표현이 달라져도 판정이 유지되는지 본다.
HELD = {
    "dev": (
        ["도킹스테이션", "터치패드", "헤드폰", "무선 랜카드", "보조 모니터", "카드 리더기"],
        [
            "라디오 편집",
            "도서관 열람",
            "제품 렌더링",
            "동아리 발표",
            "박물관 전시",
            "매장 재고 관리",
        ],
    ),
    "test": (
        ["모니터 암", "무선 동글", "블루투스 어댑터", "태블릿 거치대", "숫자 키패드", "USB 허브"],
        [
            "병원 접수",
            "원격 수업 진행",
            "공방 주문 관리",
            "음원 마스터링",
            "공연 자막 송출",
            "쇼룸 전시",
        ],
    ),
}
topic = v7.build.topic
obj = v7.build.obj
key = v7.build.key


def condition(k, r, i, boards):
    """원본과 대조 문항은 구매 결정을 바꿀 수 있는 조건 하나만 바꾼다."""
    n = r.randint
    part = r.choice(PARTS)
    if k == "stock":
        need = n(2, 30)
        e = dict(part=part, need=need, have=[0, need - 1, n(1, need - 1)][i % 3])
        return e, e | dict(have=need + (0 if i % 2 else n(1, 8)))
    if k == "clearance":
        gpu = r.choice([True, False])
        limit = n(246, 405) if gpu else n(100, 193)
        gap = n(1, 12)
        e = dict(part="그래픽카드" if gpu else "쿨러", size=limit + gap, limit=limit)
        return e, e | dict(size=limit - (gap if i % 3 else 0))
    if k == "quote":
        e = dict(part=part, before=n(6200, 47000) * 100, delta=n(51, 4210) * 100)
        return e, e | dict(delta=-e["delta"])
    if k == "balance":
        limit = n(70, 380)
        gap = n(1, 38)
        e = dict(
            part=r.choice(["팬", "케이블", "허브", "마우스패드"]),
            quantity=n(1, 5),
            limit=limit,
            spent=limit + gap,
        )
        return e, e | dict(spent=limit - (gap if i % 3 else 0))
    if k == "correction":
        amount = n(55, 440)
        old = amount + r.choice([-1, 1]) * n(1, 39)
        return dict(amount=amount, old=old), dict(amount=old, old=amount)
    if k == "reuse":
        a, b = r.sample(PARTS, 2)
        while a in b or b in a:
            a, b = r.sample(PARTS, 2)
        return dict(keep=[a], buy=[b]), dict(keep=[b], buy=[a])
    if k == "standard":
        if i % 2:
            doc = r.choice(boards)
            e = {x: doc[x] for x in ("board", "model", "chunk")}
        else:
            e = dict(board=r.choice([4, 5]), model=f"가상 보드 {n(100, 999)}")
        return e | dict(ram=e["board"]), e | dict(ram=9 - e["board"])
    if k == "needs":
        return dict(budget=None), dict(budget=n(60, 390))
    if k == "performance":
        asked, other = r.sample(RES, 2)
        e = dict(
            asked=asked,
            measured=asked,
            fps=n(30, 230),
            game=r.choice(
                ["가상 레이싱", "가상 RPG", "가상 슈팅", "가상 전략 게임", "가상 비행 게임"]
            ),
        )
        return e, e | dict(measured=other)
    if k == "dispatch":
        return dict(part=part, day=None), dict(part=part, day=r.choice(DAYS) + "요일")
    raise ValueError(k)


def conversation(k, e, r, context, held=False):
    """누락 정보, 상충하는 과거 요청, 추가 구매 등 실제로 후속 질문에 쓰이는 맥락."""
    use = context["use"]
    part = e.get("part")
    if k == "reuse":
        a, b = sorted(e["keep"] + e["buy"])
        history = [
            f"{use}용인데 {topic(a)} 있고 {topic(b)} 새로 살 생각이었어요.",
            "최종 목록에서 다시 쓸 부품과 살 부품을 나눠 볼게요.",
            f"최종적으로 {topic(e['keep'][0])} 그대로 쓰고 {topic(e['buy'][0])} 새로 살게요.",
            "네, 마지막에 정하신 기준으로 볼게요.",
        ]
    elif k == "correction":
        a, b = sorted([e["amount"], e["old"]])
        history = [
            f"{use}에 쓸 거예요. {a}만 원 선하고 {b}만 원 선 두 가지로 봐주세요.",
            "두 예산을 비교하시는군요. 적용할 금액이 결정되면 알려 주세요.",
            f"{e['amount']}만 원으로 결재 났어요. 다른 안은 취소예요.",
            "정해진 한도에 맞춰 볼게요.",
        ]
    elif k == "needs":
        history = [
            r.choice(
                [
                    f"{use}용 데스크톱을 처음 맞춰 봐요.",
                    f"이번에 {use} 때문에 PC 한 대가 필요해요.",
                    f"주로 {use}에 쓸 건데 뭐부터 봐요?",
                    f"집에서 {use} 작업할 컴퓨터를 사려고 해요.",
                ]
            ),
            r.choice(
                [
                    "우선 예산과 구성 범위를 좁혀 볼게요.",
                    "필요한 조건을 차례로 확인할게요.",
                    "네, 말씀하신 용도에 맞춰 살펴볼게요.",
                ]
            ),
        ]
        if e["budget"]:
            history.extend(
                [f"전부 합쳐서 {e['budget']}만 원까지예요.", "그 한도 안에서 살펴볼게요."]
            )
    elif k == "quote":
        history = [
            f"{use}용 세트가 {e['before']:,}원이었죠?",
            "네, 변경 전 합계예요.",
            f"{topic(part)} {'추가' if e['delta'] > 0 else '제외'}해 주세요.",
            "변경한 내역을 기준으로 안내할게요.",
        ]
    elif k == "stock":
        history = [
            f"{use} 팀에서 같이 쓸 {part} {e['need'] + 1}개 보고 있어요.",
            "필요한 수량이 맞는지 확인해 주세요.",
            f"다시 세 보니 {e['need']}개면 돼요.",
            "정정하신 수량으로 확인할게요.",
        ]
    elif k == "performance":
        history = [
            f"{e['game']} 할 때 {context['screen']} 화면을 써요.",
            "어떤 해상도의 측정 결과를 원하세요?",
            f"새 모니터 기준으로 {e['asked']}만 궁금해요.",
            "해당 해상도에서 측정한 자료를 확인할게요.",
        ]
    elif k == "standard":
        history = [
            f"{use}용으로 {e['model']} 모델을 생각 중이에요.",
            "가지고 계신 램의 세대를 알 수 있을까요?",
            f"포장에 DDR{e['ram']}라고 돼 있어요.",
            "보드가 지원하는 규격과 비교해 볼게요.",
        ]
    elif k == "balance":
        history = [
            f"{use}용으로 {e['limit']}만 원까지 쓸 수 있어요.",
            "어디까지 포함해서 계산할까요?",
            f"{part} {e['quantity']}개까지 포함해 주세요.",
            "말씀하신 항목까지 합쳐 볼게요.",
        ]
    elif k == "clearance":
        history = [
            f"{use}용 PC에 {obj(part)} 달고 싶어요. 케이스가 {e['limit'] + 5}mm까지 되는 것 같아요.",
            "설명서의 허용 치수를 다시 확인해 주실래요?",
            f"{e['limit'] + 5}mm로 봤는데 다시 읽으니 {e['limit']}mm네요.",
            "마지막 수치를 기준으로 대조할게요.",
        ]
    else:
        history = [
            f"{use} 일정 때문에 {obj(part)} 사려는데요.",
            "언제까지 필요하세요?",
            f"{context['day']}요일 행사가 있어서 그 전에 받아야 해요.",
            "출고 일정과 수령일을 따로 확인해 볼게요.",
        ]
    if held:
        history[1] = "네, 확인된 조건을 살펴볼게요."
        if len(history) > 2:
            history[-1] = "그 부분도 반영하겠습니다."
        history[0] = "상담 이어 갈게요. " + history[0]
        if k == "correction":
            history[0] = f"견적 요청서 초안에는 {e['old']}만 원을 적어 놨어요."
            history[2] = (
                f"방금 승인서가 왔는데 최종 상한이 {e['amount']}만 원이에요. 초안은 무시해요."
            )
        elif k == "stock":
            history[2] = f"인원이 바뀌어서 필요한 건 이제 딱 {e['need']}개입니다."
        elif k == "clearance":
            history[2] = f"앞서 {e['limit'] + 5}mm라고 했던 건 오타고 허용치는 {e['limit']}mm래요."
        elif k == "reuse":
            history[2] = (
                f"견적에 {obj(e['buy'][0])} 넣고 {topic(e['keep'][0])} 집에 있는 걸 가져올게요."
            )
        elif k == "quote":
            history[2] = (
                f"{topic(part)} {'한 개 더 넣는' if e['delta'] > 0 else '빼는'} 걸로 정했어요."
            )
        elif k == "needs" and e["budget"]:
            history[2] = f"지출은 {e['budget']}만 원을 넘기면 안 돼요."
    elif k in ("quote", "correction", "reuse", "clearance", "balance") and r.random() < 0.35:
        history = history[-2:]
    return history


def target(k, e, r, use):
    pick = r.choice
    p = e.get("part")
    if k == "correction":
        x = e["amount"]
        return pick(
            [
                f"{x}만 원입니다.",
                f"{x}만 원이에요.",
                f"확정 예산은 {x}만 원이에요.",
                f"승인된 한도는 {x}만 원입니다.",
                f"최종 예산은 {x}만 원입니다.",
            ]
        )
    if k == "quote":
        x = e["before"] + e["delta"]
        label = pick(
            [
                "최종 합계는",
                "수정한 견적은",
                "변경 후 총액은",
                "다시 합친 금액은",
                "최종 금액은",
                f"{p} {'추가' if e['delta'] > 0 else '제외'} 후 총액은",
            ]
        )
        return f"{label} {x:,}원" + pick(["이에요.", "입니다."])
    if k == "balance":
        a = e["spent"]
        gap = e["limit"] - a
        begin = pick(
            [
                f"{p} {e['quantity']}개까지 합쳐",
                f"{p} 비용을 포함해",
                "요청하신 구성으로",
                f"한도 {e['limit']}만 원 기준으로",
                "말씀하신 조건으로",
            ]
        )
        if not gap:
            return f"{begin} 총 {a}만 원이라 예산에 딱 맞아요."
        note = (
            pick(
                [f"{gap}만 원이 남아요.", f"잔액은 {gap}만 원입니다.", f"{gap}만 원 여유가 있어요."]
            )
            if gap > 0
            else pick(
                [
                    f"예산보다 {-gap}만 원이 더 필요해요.",
                    f"한도를 {-gap}만 원 초과해요.",
                    f"{-gap}만 원이 부족해요.",
                ]
            )
        )
        return f"{begin} 총 {a}만 원이에요. {note}"
    if k == "stock":
        a, b = e["have"], e["need"]
        if not a:
            answer = pick(
                [
                    f"{topic(p)} 품절이라 {b}개를 한 번에 구매하기 어려워요.",
                    f"현재 {p} 재고가 없어 {b}개 모두 주문할 수 없어요.",
                    f"요청하신 {p} {b}개는 지금 품절이에요.",
                ]
            )
        elif a < b:
            answer = pick(
                [
                    f"{p} 재고가 {a}개라 요청하신 {b}개에서 {b - a}개가 부족해요.",
                    f"현재 {p} {a}개만 있어 {b - a}개가 모자라요.",
                    f"{topic(p)} {a}개 남아 있어요. {b}개를 맞추려면 {b - a}개가 더 필요해요.",
                ]
            )
        else:
            answer = pick(
                [
                    f"{p} 재고가 {a}개라 {b}개 모두 구매 가능해요.",
                    f"{topic(p)} 현재 {a}개로, 요청하신 {b}개를 주문할 수 있어요.",
                    f"현재 {p} 재고는 {a}개여서 {b}개를 확보할 수 있어요.",
                ]
            )
        return answer
    if k == "clearance":
        a, b = e["size"], e["limit"]
        field = "그래픽카드 길이" if p == "그래픽카드" else "쿨러 높이"
        first = pick(
            [
                f"{field}는 {a}mm, 케이스 한도는 {b}mm예요.",
                f"허용치는 {b}mm이고 {field}는 {a}mm입니다.",
                f"{field}가 {a}mm이고 최대 {b}mm까지 허용돼요.",
            ]
        )
        if a == b:
            return first + pick([" 치수상 딱 맞아요.", " 이 기준은 통과하지만 추가 공간은 없어요."])
        return (
            first
            + " "
            + (
                pick(
                    [
                        f"{b - a}mm 여유가 있어 치수상 들어가요.",
                        f"장착 기준을 통과하고 {b - a}mm가 남아요.",
                        f"이 치수로는 {b - a}mm 남습니다.",
                    ]
                )
                if a < b
                else pick(
                    [
                        f"{a - b}mm 초과해 장착할 수 없어요.",
                        f"{a - b}mm가 부족해 들어가지 않아요.",
                        f"한도를 {a - b}mm 초과해 설치가 어려워요.",
                    ]
                )
            )
        )
    if k == "standard":
        b, m = e["board"], e["ram"]
        start = pick(
            [
                f"보드는 DDR{b}, 램은 DDR{m}라",
                f"램은 DDR{m}이고 보드는 DDR{b}라",
                f"이 메인보드는 DDR{b}, 보유 메모리는 DDR{m}라",
                f"가지고 계신 램은 DDR{m}, 이 보드는 DDR{b}라",
                f"확인한 보드 규격은 DDR{b}, 기존 램은 DDR{m}라",
                f"보드는 DDR{b}용이고 메모리는 DDR{m}라",
            ]
        )
        if b == m:
            return start + pick(
                [
                    " 세대가 같아요. 해당 키트의 지원 여부는 따로 확인해야 해요.",
                    " 규격은 일치해요. 개별 제품의 동작은 추가 확인이 필요해요.",
                    " 세대는 맞아요. 키트 모델명까지 확인하면 더 정확해요.",
                    " 세대가 같아요. 메모리 지원 목록도 확인해 주세요.",
                    " 세대는 일치해요. 이 정보만으로 작동까지 확답하기는 어려워요.",
                ]
            )
        return start + pick(
            [
                " 규격이 달라요. 보드에 맞는 세대로 골라 주세요.",
                f" 서로 맞지 않아요. DDR{b} 메모리가 필요해요.",
                " 세대가 달라 그대로 사용할 수 없어요.",
                " 세대가 달라요. 구매 전에 램 규격부터 확인해 주세요.",
                f" 세대가 달라요. 지금 램을 쓰려면 DDR{m} 보드가 필요해요.",
            ]
        )
    if k == "reuse":
        a, b = e["keep"][0], e["buy"][0]
        return pick(
            [
                f"{topic(a)} 재사용하고 {topic(b)} 새로 구매하는 계획이에요.",
                f"{topic(b)} 교체하고 {topic(a)} 그대로 쓰기로 하셨어요.",
                f"{topic(a)} 유지하고 {topic(b)} 구매하기로 하셨어요.",
                f"{topic(b)} 신규 구매 대상이고 {topic(a)} 재사용 대상입니다.",
            ]
        )
    if k == "performance":
        a = e["asked"]
        if a != e["measured"]:
            return pick(
                [
                    f"{e['game']}의 {a} 실측 자료는 없어요.",
                    f"{e['game']} 테스트는 {e['measured']}에서만 진행해 {a} 측정값은 없어요.",
                    f"{e['game']}의 {a} 평균은 확인되지 않았어요.",
                    f"{e['measured']}에서만 측정해 {a} 평균은 알 수 없어요.",
                    f"{a} 평균은 확인되지 않았어요. {e['measured']} 결과로 대신하기는 어려워요.",
                ]
            )
        return pick(
            [
                f"{e['game']}의 {a} 실측 평균은 {e['fps']} FPS예요.",
                f"{a}에서 측정한 평균은 {e['fps']}프레임입니다.",
                f"해당 테스트에서 {a} 평균은 {e['fps']} FPS였어요.",
            ]
        )
    if k == "dispatch":
        day = e["day"]
        first = (
            pick(
                [
                    f"{topic(p)} {day} 출고 예정이에요.",
                    f"{p} 발송 예정일은 {day}입니다.",
                    f"{day}에 {obj(p)} 발송할 예정이에요.",
                ]
            )
            if day
            else pick(
                [
                    f"{p} 출고일은 미정이에요.",
                    f"{topic(p)} 발송 날짜가 정해지지 않았어요.",
                    f"{p} 출고 일정은 확인되지 않았어요.",
                ]
            )
        )
        return first + pick(
            [
                " 도착일은 아직 미정입니다.",
                " 행사 전 수령은 보장하기 어려워요.",
                " 배송 완료일은 알 수 없어요.",
                " 받으실 날짜는 확인되지 않아 도착 보장은 어려워요.",
            ]
        )
    if k == "needs":
        if e["budget"]:
            return pick(
                [
                    f"{e['budget']}만 원 안에 모니터까지 포함할까요?",
                    f"{use}용 본체와 함께 모니터도 예산에 넣을까요?",
                    f"{use}에 쓰실 모니터까지 {e['budget']}만 원에 맞출까요?",
                    f"말씀하신 {e['budget']}만 원은 모니터를 포함한 금액인가요?",
                ]
            )
        return pick(
            [
                f"{use}용 PC에 쓸 수 있는 금액을 알려 주실래요?",
                f"{use}용 컴퓨터는 예산을 어느 정도로 잡으셨나요?",
                f"{use}용으로 예산은 어느 정도 생각하세요?",
                f"{use}에 쓰실 PC의 최대 예산은 얼마인가요?",
                f"{use}용으로 생각하신 가격대를 알려 주실 수 있을까요?",
            ]
        )
    raise ValueError(k)


def row_for(k, e, r, split, ctx, question):
    history = conversation(k, e, r, ctx, split != "train")
    evidence = facts(k, e)
    if k == "needs":
        evidence += " / 사용 목적 " + ctx["use"]
    if "also" in e:
        evidence += "\n별도 견적 · " + facts("quote", e["also"])
    row = dict(source="synthetic", topic=k, history=history, question=question, facts=evidence)
    if "chunk" in e:
        row["evidence_id"] = e["chunk"]
    if split == "train":
        answer = target(k, e, r, ctx["use"])
        if "also" in e:
            q = e["also"]
            answer = (
                answer.rstrip(".") + f". 별도 견적 합계는 {q['before'] + q['delta']:,}원입니다."
            )
        row["answer"] = answer
    return row


def context(r):
    return dict(use=r.choice(USES), screen=r.choice(RES), day=r.choice(DAYS))


def training(boards, reserved):
    from questions import QUESTIONS

    r = random.Random(SEED)
    seen = set()
    counts = Counter()
    for n in range(SIZES[-1]):
        k = TOPICS[n % len(TOPICS)]
        i = n // len(TOPICS)
        for _ in range(1000):
            ctx = context(r)
            e = condition(k, r, i, boards)[r.randrange(2)]
            question = r.choice(QUESTIONS[k][0].split("|"))
            if k == "stock" and i % 4 == 1:
                add = condition("quote", r, i, boards)[i % 2 if i % 3 else 0]
                if add["part"] == e["part"]:
                    continue
                e["also"] = add
                question += f" 별도로 {add['part']} {'추가' if add['delta'] > 0 else '제외'}한 견적 합계도 부탁해요."
            if r.random() < 0.55:
                question = (
                    r.choice(
                        [
                            "헷갈려서요. ",
                            "그럼 ",
                            "확인차 물어볼게요. ",
                            "짧게 부탁해요. ",
                            "마지막 조건으로요. ",
                            "처음 사 봐서 그런데요, ",
                        ]
                    )
                    + question
                )
            row = row_for(k, e, r, "train", ctx, question)
            if "also" in e and row["answer"].count(".") > 2:
                continue
            signature = tuple(row["history"] + [row["facts"], question])
            if row["facts"] in reserved or signature in seen or counts[row["answer"]] >= 65:
                continue
            g = grade({"topic": k, "expected": e}, row["answer"])
            if not passed(g):
                raise ValueError((k, e, row["answer"], g))
            seen.add(signature)
            counts[row["answer"]] += 1
            yield dict(id=f"v8-train-{n + 1:05}", **row)
            break
        else:
            raise ValueError(f"{k} 중복 한도 초과")


def evaluation(split, boards):
    from questions import QUESTIONS

    r = random.Random(SEED + split)
    items = []
    for k in TOPICS:
        for i in range(6):
            ctx = context(r)
            products, uses = HELD[split]
            ctx["use"] = uses[i]
            pair = condition(k, r, i, boards)
            if k in ("stock", "quote", "dispatch", "balance"):
                pair = tuple(e | dict(part=products[i]) for e in pair)
            if k == "reuse":
                a, b = products[i], products[(i + 1) % 6]
                pair = (dict(keep=[a], buy=[b]), dict(keep=[b], buy=[a]))
            if k == "performance":
                game = "가상 야구" if split == "dev" else "가상 축구"
                pair = tuple(e | dict(game=game) for e in pair)
            if k == "standard" and i % 2 == 0:
                pair = tuple(
                    e | dict(model=f"가상 보드 {'X' if split == 'dev' else 'Y'}-{i}") for e in pair
                )
            if k == "standard" and i % 2:
                doc = boards[i // 2]
                pair = tuple(e | dict(model=doc["model"], chunk=doc["chunk"]) for e in pair)
            q = QUESTIONS[k][1 if split == "dev" else 2].split("|")[i % 3]
            if k == "stock" and i >= 4:
                add = condition("quote", r, i, boards)[i % 2]
                add["part"] = "연장 케이블"
                pair = tuple(e | dict(also=add) for e in pair)
                q += f" 별개로 연장 케이블 {'추가' if add['delta'] > 0 else '제외'} 후 견적 합계도 주세요."
            for j, e in enumerate(pair):
                row = row_for(k, e, r, split, ctx, q)
                items.append(
                    dict(id=f"v8-{split}-{k}-{i}-{j}", pair=f"{split}-{k}-{i}", **row, expected=e)
                )
    r.shuffle(items)
    return items


def stats(rows):
    return dict(
        rows=len(rows),
        topics=dict(Counter(x["topic"] for x in rows)),
        history_pairs=dict(Counter(str(len(x["history"]) // 2) for x in rows)),
        grounded=sum("evidence_id" in x for x in rows),
        combined=sum("\n" in x["facts"] for x in rows),
        questions=len({key(x["question"]) for x in rows}),
        dialogues=len({key(" ".join(x["history"] + [x["question"]])) for x in rows}),
        answers=len({x["answer"] for x in rows}),
        answer_forms=len({key(x["answer"]) for x in rows}),
        most_repeated=Counter(x["answer"] for x in rows).most_common(1)[0][1],
    )


def prepare(out=DATA):
    boards = offline_boards()
    if len(boards) < 12 or len({b["model"] for b in boards}) != len(boards):
        raise ValueError("검증 가능한 제조사 자료 부족 또는 중복")
    splits = {"dev": evaluation("dev", boards[-6:-3]), "test": evaluation("test", boards[-3:])}
    reserved = {r["facts"] for rows in splits.values() for r in rows}
    splits["train"] = list(training(boards[:-6], reserved))
    seen = {
        key(row["question"])
        for base in (v7.HERE, v7.HERE.parent)
        for split in ("dev", "test", "train")
        for row in v7.build.load(base / (split + ".jsonl"))
    }
    chunks = set()
    evidence = set()
    for name, rows in splits.items():
        qs = {key(row["question"]) for row in rows}
        ids = {row["evidence_id"] for row in rows if "evidence_id" in row}
        current = {x["facts"] for x in rows}
        if seen & qs or ids & chunks or current & evidence:
            raise ValueError(
                (name, "분할 간 겹침", list(seen & qs)[:3], list(current & evidence)[:3])
            )
        evidence.update(current)
        seen.update(qs)
        chunks.update(ids)
    report = {str(n): stats(splits["train"][:n]) for n in SIZES}
    report["manufacturer_records"] = len(boards)
    report["evaluation"] = {s: len(splits[s]) for s in ("dev", "test")}
    old = replay()
    out.mkdir(parents=True, exist_ok=False)
    for split, rows in splits.items():
        with (out / f"{split}.jsonl").open("x", encoding="utf8") as f:
            for row in rows:
                print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=f)
    v7.write(out / "sources.json", boards)
    v7.write(out / "v7-replay.json", old)
    v7.write(out / "audit.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    prepare()
