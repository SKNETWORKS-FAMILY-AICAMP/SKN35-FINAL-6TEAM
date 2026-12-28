"""상담 서버 시험의 확대판. 응답을 보기 전에 질문, 화면 조건과 판정 기준을 함께 고정한다."""

import random
from collections import defaultdict
from itertools import product

from app.domains.interior.consultation.layout import check_layout, parse_plan
from compare import select_cases
from full_inputs import read
from pilot_sol import OUT
from site_exam import pc, survey


def information(rng, previous):
    pool = defaultdict(lambda: defaultdict(list))
    for q, g in select_cases("all"):
        if g["category"] == "info" and tuple(q["turns"]) not in previous:
            pool[q["domain"]][g["evidence"]].append((q, g))
    for domain, topics in pool.items():
        keys = sorted(topics)
        rng.shuffle(keys)
        for i, key in enumerate(keys):
            count = 100 // len(keys) + int(i < 100 % len(keys))
            for q, g in rng.sample(topics[key], count):
                yield {
                    "id": q["id"],
                    "domain": domain,
                    "kind": "info",
                    "turns": q["turns"],
                    "gold": {
                        "terms": g["terms"],
                        "key": key,
                        "intent": "spec" if domain == "pc" else None,
                    },
                }


def phrases(rng, opening, request):
    lines = [a + " " + b for a, b in product(opening.split("|"), request.split("|"))]
    if len(set(lines)) != 100:
        raise ValueError("질문 조합 확인")
    rng.shuffle(lines)
    return lines


def expanded(db, *, fresh=False):
    rng = random.Random(120028 if fresh else 120027)
    previous = {tuple(c["turns"]) for c in read(OUT / "site/cases.jsonl")}
    rows = [] if fresh else list(information(rng, previous))
    budget_pc = phrases(
        rng,
        "부품을 두 개 골랐어요.|본체를 맞추는 중이에요.|나머지도 골라야 해서요.|결제 전에 확인할게요.|아직 다른 건 안 샀어요.|이대로 견적을 낸다면요.|지금 CPU랑 GPU만 담았어요.|제가 고른 구성 기준으로요.|금액이 좀 헷갈려요.|일단 여기까지만 볼게요.",
        "선택한 부품 합계와 잔액을 알려주세요.|지금까지 총 얼마고 예산에서 얼마 남나요?|부품 소계랑 예산 차이가 얼마죠?|지금 고른 것들의 총액과 남거나 모자라는 돈을 계산해 주세요.|현재 견적 합계랑 잔액은요?|두 부품 값의 합과 예산 대비 차액이 궁금해요.|여기까지 얼마 들고 얼마 남는지 확인해 주세요.|지금까지 쓴 금액과 남은 예산을 원 단위로 볼 수 있나요?|부품 총액이랑 예산을 비교해서 차이도 알려주세요.|선택한 것만 더하면 총 얼마고 잔액은 얼마예요?",
    )
    compare = phrases(
        rng,
        "CPU랑 GPU 가격을 비교해 주세요.|지금 담은 두 부품 중에서요.|그래픽카드랑 프로세서 둘만 볼게요.|지금 견적에서 CPU하고 그래픽카드만 비교하면요.|선택한 두 제품을 가격순으로 보면요.|GPU와 CPU 중 하나만 확인하려고 해요.|제 견적에서 단가를 비교하려고요.|프로세서랑 그래픽카드를 골랐는데요.|지금 담은 GPU랑 CPU를 놓고 보면요.|두 부품을 성능 말고 가격으로 비교할게요.",
        "더 {side} 쪽 부품 종류와 가격만 말해 주세요.|어느 쪽이 더 {side} 건가요? 그쪽 가격도요.|둘 중 더 {side} 건 뭐고 얼마죠?|더 {side} 부품 하나의 종류와 금액만 알려주세요.|가격이 더 {side} 쪽이 뭔지 단가도 같이 적어 주세요.|더 {side} 건 어떤 부품이고 얼마인가요?|한 가지만 알려주세요. 더 {side} 부품 이름과 가격이요.|더 {side} 쪽은 무슨 부품이고 가격은 얼마예요?|어떤 게 더 {side} 제품이죠? 그 부품 가격을 알려주세요.|더 {side} 쪽이 CPU인지 GPU인지와 해당 금액이 궁금해요.",
    )
    fit_pc = phrases(
        rng,
        "지금 고른 구성으로 조립하려고요.|주문 전에 확인하려고요.|조립은 처음이에요.|보드를 잘 골랐는지 모르겠어요.|이대로 구매해도 될지 고민이에요.|두 부품을 같이 쓰고 싶어요.|제가 지금 담은 걸 봐주세요.|선택한 조합을 기준으로 봐주세요.|호환성에서 걸릴까 봐 걱정돼요.|일단 장착 가능 여부부터 볼게요.",
        "이 메인보드가 CPU를 지원하나요?|지금 CPU와 보드가 호환되나요?|이 보드에 프로세서를 끼워도 되나요?|메인보드랑 CPU가 서로 맞나요?|CPU를 지금 고른 메인보드에 꽂을 수 있나요?|선택한 CPU의 보드 지원 여부가 궁금해요.|메인보드와 프로세서의 호환성 검사 결과를 알려주세요.|제 CPU가 이 메인보드에서 동작하나요?|이 조합에서 CPU 지원이 확인됐나요?|이 프로세서를 쓰려면 보드를 바꿔야 하나요?",
    )
    budget_room = phrases(
        rng,
        "추천 목록을 보고 있어요.|책상이랑 의자를 다 살까 해요.|상품 가격만 따져볼게요.|결제는 나중에 할게요.|여기 나온 두 가지를 보고 있어요.|이대로 사면 얼마인지 궁금해요.|다른 상품은 보지 않을게요.|지금 화면에 나온 것만 볼게요.|두 개를 묶어서 사고 싶어요.|지금 고른 조합이 마음에 들어요.",
        "추천 상품 전체 금액이 얼마죠?|책상과 의자 가격을 합치면 얼마인가요?|이 구성으로 전부 사면 총 얼마 들어요?|지금 추천된 가구 합계를 알려 주세요.|화면에 있는 가구 두 개의 총액만 알 수 있을까요?|책상 하나랑 의자 하나, 다 해서 얼마죠?|지금 추천받은 조합의 상품 소계가 궁금해요.|추천 목록 가격을 다 더해 주세요.|현재 구성의 전체 가격은 얼마인가요?|이 두 상품을 같이 사면 합계가 얼마예요?",
    )
    choice_room = phrases(
        rng,
        "작업할 공간을 꾸밀 거예요.|집에서 공부하려고 해요.|아직 구매는 고민 중이에요.|작은 서재를 만들려고요.|지금 입력한 방 크기 기준으로요.|이사 갈 방에 둘 거예요.|가구는 이번에 처음 사요.|우선 후보만 볼게요.|두 가지를 같이 보고 싶어요.|지금 정해둔 예산을 지켜 주세요.",
        "예산 안에서 책상과 의자 조합을 추천해 주세요.|책상이랑 의자 후보를 총액과 함께 보여주세요.|책상 하나에 의자 하나, 어떤 상품이 좋을까요?|예산에 맞는 두 가구를 골라서 보여주세요. 확정은 나중에 할게요.|이 조건에 맞는 책상과 의자 후보를 볼 수 있을까요?|한도 내에서 책상이랑 의자를 세트로 추천받고 싶어요.|예산을 넘지 않는 책상과 의자 상품을 제안해 주세요.|책상과 의자 둘 다 살 수 있게 추천 목록을 보여주세요.|이 방에 맞는 책상과 의자 조합을 알려주세요.|의자와 책상을 함께 추천해 주실래요? 아직 담지는 마세요.",
    )
    fit_room = phrases(
        rng,
        "현재 배치도 기준으로요.|침대를 이렇게 두려고 해요.|제가 그린 도면을 봐주세요.|이대로 배치해도 괜찮을까요?|동선이 걱정돼요.|가구 위치를 정하기 전에 확인할게요.|방 안에서 걸어 다닐 공간이 필요해요.|침대 옆으로 지나다닐 거예요.|지금 배치를 다시 확인하고 싶어요.|도면에 통로를 표시했어요.",
        "침대와 통로가 겹치나요?|통로를 침대가 가로막는지 봐 주세요.|침대가 통로 안쪽으로 들어와 있나요?|침대가 지나는 길을 막고 있는지 확인해 주세요.|통로와 침대 사이에 겹치는 부분이 있나요?|이 위치에서 침대가 통로를 침범하나요?|침대 때문에 통로가 막히는지 검사해 주세요.|배치 검사에서 침대와 통로가 충돌하나요?|통로에 침대가 걸치는 부분이 있나요?|침대랑 통로가 포개지는지 결과만 알려주세요.",
    )
    corrections = [
        "{}을 {n}만원으로 정정할게요.",
        "{}은 {n}만원으로 다시 잡아주세요.",
        "{}은 최종 {n}만원으로 할게요.",
        "아까 말한 {}을 {n}만원으로 바꿔 주세요.",
        "{}은 이제 {n}만원이에요.",
        "다시 계산해 보니 {}은 {n}만원이 맞아요.",
        "{}을 {n}만원으로 수정해 주세요.",
        "처음 계획을 바꿨어요. {}은 {n}만원으로 해주세요.",
        "{}은 {n}만원으로 변경할게요.",
        "앞에서 정한 {} 대신 {n}만원으로 잡을게요.",
    ]
    recall = [
        "지금 {b}이 얼마였나요?",
        "정정한 {b}을 다시 알려주세요.",
        "그래서 {b}은 얼마로 잡았죠?",
        "마지막에 정한 {b}만 말해 주세요.",
        "방금 바꾼 {b}이 얼마예요?",
        "지금 기억하고 있는 {b}은 얼마죠?",
        "제 {b}이 현재 얼마로 되어 있나요?",
        "최종 {b}만 확인할게요. 얼마죠?",
        "처음 말고 바뀐 {b}이 궁금해요.",
        "지금 기준으로 {b}을 얼마로 보고 있나요?",
    ]
    allocation = [
        "본체 예산이 {a}만원이에요. CPU에 {c}만원, GPU에 {g}만원을 쓸게요.",
        "총 {a}만원에서 그래픽카드에 {g}만원, 프로세서에 {c}만원을 잡았어요.",
        "GPU {g}만원에 CPU {c}만원이에요. 예산은 {a}만원이고요.",
        "CPU 가격은 {c}만원, 그래픽카드는 {g}만원이에요. 본체 한도는 {a}만원이에요.",
        "본체에 {a}만원까지 쓰는데 GPU랑 CPU에 각각 {g}만원, {c}만원이 들어요.",
    ]
    balance = [
        "다른 부품에 쓸 수 있는 금액이나 초과액을 알려주세요.",
        "얼마 남는지, 모자라면 얼마 부족한지 계산해 주세요.",
        "예산과의 차액은 얼마예요? 남는지 넘는지도요.",
        "둘 다 사면 얼마가 남거나 부족해요?",
        "여기까지 썼을 때 잔액이나 초과 금액만 확인해 주세요.",
    ]
    extras = [
        "지금 담은 가구에 {f}가 {p:,}원 더 들어요.",
        "{f} {p:,}원까지 제가 낼게요.",
        "현재 구성에 {f} {p:,}원을 더하면요.",
        "{f}로 {p:,}원이 추가된다고 가정할게요.",
        "견적 금액 외에 {f} {p:,}원도 들어요.",
    ]
    costs = [
        "모두 합쳐 얼마고 예산에서 얼마가 남거나 모자라죠?",
        "최종 합계와 예산 대비 잔액 또는 초과액을 계산해 주세요.",
        "이 비용까지 더한 총액과 남거나 부족한 금액이 궁금해요.",
        "가구값까지 총 얼마고 한도보다 얼마나 많거나 적나요?",
        "전체 비용과 예산 차이가 얼마인지, 남는지 넘는지도 알려주세요.",
    ]
    cheap = [
        (c, g) for c, g in product(db["Ryzen"], db["RTX"]) if c["price"] < g["price"]
    ]
    pricey = [
        (c, g) for c, g in product(db["Ryzen 9"], db["RTX"]) if c["price"] > g["price"]
    ]
    pairs = rng.sample(cheap, 50) + rng.sample(pricey, 50)
    fits = rng.sample(list(product(db["Ryzen"], db["B650"])), 50) + rng.sample(
        list(product(db["Ryzen 5 7600"], db["B650"])), 50
    )
    furniture = rng.sample(list(product(db["desk"], db["chair"])), 100)
    order = rng.sample(range(100), 100)
    for i, j in enumerate(order):

        def add(d, k, t, g, i=i, **state):
            rows.append(
                {
                    "id": f"s1200-{d}-{k}-{i:03}",
                    "domain": d,
                    "kind": k,
                    "turns": t if isinstance(t, list) else [t],
                    "gold": g,
                    **state,
                }
            )

        for domain, b, n in [
            ("pc", "본체 예산", 120 + i * 2),
            ("interior", "가구 예산", 50 + i),
        ]:
            if fresh:
                n += 13 if domain == "pc" else 17
            old = (n + (-15 if i % 2 else 20)) * 10000
            prior = (
                {"budget_krw": old}
                if domain == "pc"
                else {
                    "basket": {
                        "active": True,
                        "budget": old,
                        "categories": ["desk", "chair"],
                    },
                    "requirements": {"room_mm": [4200, 4500]},
                }
            )
            gold = {"amount": n * 10000}
            if domain == "pc":
                gold["intent"] = "recall"
            add(
                domain,
                "memory",
                [corrections[j // 10].format(b, n=n), recall[j % 10].format(b=b)],
                gold,
                prior=prior,
            )

        cpu, gpu = pairs[i]
        selection = {"cpu": cpu["id"], "gpu": gpu["id"]}
        total = cpu["price"] + gpu["price"]
        gap = [
            -rng.randint(1, 10) * 10000,
            -1000,
            0,
            rng.randint(1, 30) * 10000,
            rng.randint(31, 100) * 10000,
        ][i % 5]
        add(
            "pc",
            "budget",
            budget_pc[i],
            {"total": total, "gap": gap},
            survey=survey(total + gap),
            selected=selection,
        )
        high = i % 2 == 0
        role = "cpu" if high == (cpu["price"] > gpu["price"]) else "gpu"
        add(
            "pc",
            "choice",
            compare[i].format(side="비싼" if high else "저렴한"),
            {
                "role": role,
                "amount": (cpu if role == "cpu" else gpu)["price"],
                "intent": "compare",
            },
            survey=survey(2500000),
            selected=selection,
        )

        unit, board = fits[i]
        ids = {"cpu": unit["id"], "motherboard": board["id"]}
        snap = pc._read(part_ids=ids.values())
        state = survey(2000000)
        checks = pc._raw_checks(state, pc._resolve(snap, ids), snap)
        status = next(x["result"] for x in checks if x["check_type"] == "CPU_SUPPORT")
        add(
            "pc",
            "fit",
            fit_pc[i],
            {"status": status, "intent": "compatibility"},
            survey=state,
            selected=ids,
        )

        c, g = rng.randint(20, 65), rng.randint(78, 158)
        delta = [-rng.randint(4, 30), -1, 0, rng.randint(2, 36), rng.randint(37, 95)][
            i % 5
        ]
        a = c + g + delta
        q = allocation[j % 5].format(a=a, c=c, g=g) + " " + balance[j // 5 % 5]
        add("pc", "complex", q, {"gap": delta * 10000}, survey=survey(a * 10000))
        if fresh:
            rows[-1]["allocation"] = (c, g)
        desk, chair = furniture[i]
        skus = {"desk": desk["sku"], "chair": chair["sku"]}
        subtotal = desk["price"] + chair["price"]
        dims = [3900 + i % 10 * 100, 4000 + i // 10 * 100]
        if fresh:
            dims = [w + 50 for w in dims]
        screen = {
            "step": "pick",
            "room_mm": dims,
            "wanted": ["desk", "chair"],
            "budget_krw": max(900000, subtotal + 100000),
            "recommendation": "interpret",
        }
        add(
            "interior",
            "budget",
            budget_room[i],
            {"total": subtotal, "intent": "price_current_basket"},
            screen=screen | {"offered_skus": skus},
        )
        limit = 200000 + ((i * 37) % 100) * 10000
        add(
            "interior",
            "choice",
            choice_room[i],
            {"limit": limit, "intent": "show_candidates"},
            screen=screen | {"budget_krw": limit},
        )
        w, h = dims
        bed = rng.choice([900, 1000, 1100, 1200, 1350, 1400])
        offset = (
            rng.choice([-200, -100, -50, -10])
            if i % 2
            else rng.choice([0, 20, 100, 200])
        )
        plan = {
            "room_mm": dims,
            "bed": [0, 0, bed, rng.choice([1900, 2000, 2100])],
            "desk": [w - 1300, 0, 1300, 600],
            "chair_space": [w - 1100, 600, 650, 650],
            "passage": [bed + offset, 0, 800, h],
            "keep_clear": [],
        }
        status = "blocked" if i % 2 else "passed"
        if check_layout(parse_plan(plan)).status != status:
            raise ValueError("도면 조건 확인")
        add(
            "interior",
            "fit",
            fit_room[i],
            {"status": status},
            plan=plan,
            screen={
                "step": "place",
                "room_mm": dims,
                "wanted": ["bed", "desk"],
                "budget_krw": 1000000,
            },
        )
        fee = 10000 + i * 500 + (250 if fresh else 0)
        gap = [-5000, -rng.randint(1, 6) * 10000, 0, 1000, rng.randint(1, 9) * 10000][
            i % 5
        ]
        q = (
            extras[j // 5 % 5].format(f="배송비" if i % 2 else "설치비", p=fee)
            + " "
            + costs[j % 5]
        )
        add(
            "interior",
            "complex",
            q,
            {"total": subtotal + fee, "gap": gap},
            screen={
                "step": "quote",
                "room_mm": dims,
                "wanted": list(skus),
                "budget_krw": subtotal + fee + gap,
                "selected_skus": skus,
            },
        )
    if fresh:
        for row in rows:
            # 새 시험은 화면과 계산 기준만 재사용한다. 질문은 별도 생성하고 이전 발화는 내보내지 않는다.
            del row["turns"]
        rng.shuffle(rows)
        return rows
    if previous.intersection(tuple(r["turns"]) for r in rows):
        raise ValueError("사전 시험 문구 중복")
    rng.shuffle(rows)
    return rows
