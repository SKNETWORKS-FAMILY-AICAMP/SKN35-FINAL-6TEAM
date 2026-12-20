"""Sample fictional Korean hardware conversations from structured customer requests.

Only the offline training data builder imports this module. No evaluation examples,
model predictions or product facts are used here.
"""

from scenarios import BOARD, CPU, PAIRS, PARTS
from scenarios_v2 import hangul
from scenarios_v3 import COMPONENTS, amount, join, limit, workload

ROUTE_PER_INTENT = 30


def money(rng, won):
    """Vary how a known amount is spoken. Always keep the target in won."""
    whole, rest = divmod(won, 10000)
    if not 0 < whole < 10000 or rest % 1000:
        raise ValueError("Expected at least one 만원 and whole thousands")
    if not rest:
        return rng.choice((amount(rng, won), f"{hangul(whole)}만 원", f"{whole}만원"))
    tail = rest // 1000
    word = "" if tail == 1 else hangul(tail)
    return rng.choice(
        (f"{won:,}원", f"{whole}만 {tail}천 원", f"{hangul(whole)}만 {word}천 원", f"{won}원")
    )


def purpose_or_limit(rng):
    state, clauses = {}, []
    if rng.randrange(3):
        use, state["uses"] = workload(rng)
        clauses.append(use)
    if rng.randrange(2):
        state["budget_krw"] = rng.randrange(76, 291) * 10000
        clauses.append(limit(rng, state["budget_krw"]))
    return clauses, state


def reference(rng):
    # The same pronoun can refer to a unique candidate, a selection made earlier,
    # or neither candidate. The wording of the question alone is insufficient.
    clauses, state = purpose_or_limit(rng)
    kind = rng.choice(("CPU", "그래픽카드", "메인보드"))
    options = {"CPU": CPU, "메인보드": BOARD, "그래픽카드": rng.choice(PAIRS)}
    pair = rng.sample(options[kind], 2)
    request = rng.choice(
        (
            f"{kind} 후보를 좀 보여 주시겠어요?",
            f"지금 {kind} 고르는 중이에요.",
            f"{kind} 문의하려고요.",
            f"어떤 {kind} 제품들이 있었죠?",
            f"장바구니에서 {kind} 목록 좀 읽어 주세요.",
        )
    )
    text = join(rng, request, *clauses)
    if rng.randrange(10) == 0:
        return [
            text,
            f"후보는 {pair[0]}, {pair[1]}입니다.",
            rng.choice(
                (
                    "그 두 개를 나란히 비교해 주세요.",
                    "각각의 장단점을 알 수 있을까요?",
                    "둘은 기본 사양이 어떻게 다른 거예요?",
                )
            ),
        ], {"intent": "compare", **state, "items": pair}
    mode = rng.choice(("single", "position", "ambiguous", "ambiguous", "selected", "named"))
    i = rng.randrange(2)
    model = pair[i]
    if mode == "single":
        answer = rng.choice((f"후보가 하나입니다. {model}입니다.", f"{model} 하나를 골랐습니다."))
    else:
        answer = rng.choice(
            (
                f"위에서부터 {pair[0]}, {pair[1]}입니다.",
                f"먼저 {pair[0]}, 그다음에 {pair[1]}입니다.",
                f"1번은 {pair[0]}, 2번은 {pair[1]}입니다.",
            )
        )
    turns = [text, answer]
    ref = rng.choice(("그거", "그 제품", "방금 본 모델", "그쪽 물건", "아까 보던 거"))
    position = rng.choice(
        (
            ("먼저 적힌 제품", "나중에 적힌 제품"),
            ("앞 모델", "뒤 모델"),
            ("첫째 거", "둘째 거"),
            ("1번", "2번"),
            ("위쪽 거", "아래쪽 거"),
        )
    )[i]
    if mode == "selected":
        turns.extend((f"둘 중 {position}만 남겨 주세요.", "이제 후보는 하나예요."))
    elif mode == "position":
        ref = position
    elif mode == "named":
        ref = model
    intent, question = rng.choice(
        (
            ("stock", f"{ref} 물량은 좀 남았나요?"),
            ("price", f"{ref} 결제액부터 알려 주세요."),
            ("spec", f"{ref} 세부 사양부터 좀 볼게요."),
            ("stock", f"{ref} 금주 입고 예정인가요?"),
            ("support", f"{ref} 고장 접수는 어디로 하면 돼요?"),
            ("price", f"{ref} 값이 궁금해졌어요."),
            ("spec", f"{ref} 기본 구성품 목록 있나요?"),
        )
    )
    items = [model]
    if kind != "그래픽카드" and rng.randrange(3) == 0:
        other = rng.choice(CPU if kind == "메인보드" else BOARD)
        intent = "compatibility"
        if rng.randrange(2):
            question = f"{ref}하고 {other} 조합으로 호환될까요?"
            items.append(other)
        else:
            question = f"{other}에 {ref} 같이 써도 문제없겠죠?"
            items.insert(0, other)
    turns.append(question)
    if mode == "ambiguous":
        return turns, {"intent": "unclear", **state, "ask": "reference"}
    return turns, {"intent": intent, **state, "items": items}


def decision(rng):
    clauses, state = purpose_or_limit(rng)
    scope = rng.choice(("tower", "with_monitor"))
    state["scope"] = scope
    clauses.append(
        rng.choice(("주문은 본체만 해요.", "본체 외에는 이미 갖고 있어요."))
        if scope == "tower"
        else rng.choice(("모니터를 같이 사요.", "화면도 한 세트로 구입해요."))
    )
    request = rng.choice(("조립안 보여 주세요.", "추천 견적 부탁해요.", "구성 추천을 원합니다."))
    turn = join(rng, request, *clauses)
    count = rng.choice((1, 2, 3))
    response = (
        rng.choice(("한 가지 안으로 좁혀 드렸습니다.", "견적은 하나만 보내 드렸습니다."))
        if count == 1
        else f"제안서가 {count}개입니다. 어느 것으로 정하실까요?"
    )
    last = rng.choice(
        (
            "마음 정했어요. 그걸로 결정할게요.",
            "지금 그 안으로 진행하겠습니다.",
            "그 조합이 좋네요. 그거 채택이요.",
            "그러면 그 견적으로 할게요.",
        )
    )
    if count > 1 and rng.choice((True, False)):
        return [turn, response, last], {"intent": "unclear", **state, "ask": "reference"}
    if count > 1:
        choice = rng.randint(1, count)
        last = rng.choice((f"{choice}번 제안으로 할게요.", f"저는 {choice}번 구성을 채택합니다."))
    return [turn, response, last], {"intent": "accept", **state}


def amounts(rng):
    use, uses = workload(rng)
    kind = rng.choice(("part", "card", "card", "total", "unit", "split"))
    state = {"uses": uses}
    if kind == "part":
        part = rng.choice(COMPONENTS)
        value = rng.randint(21, 479) * 1000
        question = rng.choice(
            (f"기존 컴에서 {part}만 교체할 겁니다.", f"{part} 업그레이드 도와주세요.")
        )
        cap = rng.choice(
            (
                f"비용은 모두 {money(rng, value)} 선입니다.",
                f"공임 포함 {money(rng, value)}까지 됩니다.",
            )
        )
        return [join(rng, question, use), "지출 가능액이 어떻게 될까요?", cap], {
            "intent": "upgrade",
            **state,
            "items": [part],
            "budget_krw": value,
        }
    name = rng.choice(("GPU", "그래픽카드", "글카"))
    gpu = rng.randint(27, 99) * 10000
    total = rng.randint(111, 298) * 10000
    if kind == "card":
        intent, request = rng.choice(
            (
                ("recommend", f"{name} 제품을 추려 주세요."),
                ("upgrade", f"지금 쓰는 {name}만 교체할 거예요."),
                ("recommend", f"{name} 적당한 걸 권해 주실래요?"),
            )
        )
        value = rng.choice((money(rng, gpu), f"{hangul(gpu // 10000)}만원"))
        cap = rng.choice(
            (
                f"{name} 한도로 {value}까지 써요.",
                f"{value} 전부 카드에 배정합니다.",
                f"{name} 몫은 최대 {value}입니다.",
            )
        )
        turns = rng.choice(
            (
                [join(rng, request, use, cap)],
                [join(rng, request, use), "그래픽 전용 예산이 있나요?", cap],
            )
        )
        return turns, {"intent": intent, **state, "gpu_krw": gpu, "items": ["그래픽카드"]}
    state.update(intent="build", budget_krw=total)
    opening = rng.choice(
        ("조립 컴을 새로 구입해요.", "데스크톱 견적 하나 부탁할게요.", "PC 맞추려고 연락드렸어요.")
    )
    if kind == "unit":
        reply = rng.choice(
            (
                f"{total // 10000}까지요.",
                f"한도 {total // 10000}입니다.",
                f"최대 {hangul(total // 10000)}입니다.",
            )
        )
        return [join(rng, opening, use), "만원 단위로 합계 상한을 알려 주세요.", reply], state
    detail = rng.choice(
        (
            f"전체 {total // 10000} 생각 중이에요. 단위는 만 원이에요.",
            f"예산은 {money(rng, total)} 잡았습니다.",
            f"다 합쳐 {money(rng, total)} 이내로요.",
        )
    )
    if kind == "split":
        state["gpu_krw"] = gpu
        detail += f" 그중 {name} 쪽은 {money(rng, gpu)}입니다."
    return [join(rng, opening, use, detail)], state


def revision(rng):
    total, other = (n * 10000 for n in rng.sample(range(111, 299), 2))
    gpu, alt = (n * 10000 for n in rng.sample(range(30, 103), 2))
    start = {"budget_krw": total, "gpu_krw": gpu}
    part = rng.choice(("budget_krw", "gpu_krw"))
    value = other if part == "budget_krw" else alt
    name = (
        rng.choice(("합계", "전체 비용", "총액"))
        if part == "budget_krw"
        else rng.choice(("GPU 몫", "카드 예산", "글카 배정액"))
    )
    intro = rng.choice(
        (
            f"한도는 전부 {money(rng, total)}이고 그래픽카드에 {money(rng, gpu)} 잡습니다.",
            f"만원으로 말할게요. 그래픽 쪽이 {gpu // 10000}, 전체가 {total // 10000}입니다.",
        )
    )
    if rng.choice((True, False)):
        use, start["uses"] = workload(rng)
        intro = join(rng, intro, use)
    proposed = rng.choice(
        (
            f"{name}만 {money(rng, value)}",
            f"만 원 단위로 {name}만 {value // 10000}",
            f"{name}에 잡았던 금액 대신 {money(rng, value)}",
        )
    )
    preview = rng.choice(
        (
            f"{proposed}일 때도 한번 따져 봐 주세요.",
            f"만약 {proposed}까지 쓸 수 있다면요?",
            f"현재 조건은 유지하고 {proposed} 정도면 어떨까요?",
        )
    )
    turns = [intro, "다른 배분안도 살펴볼까요?", preview]
    if rng.randrange(3) == 0:
        turns = [
            intro,
            f"{proposed} 정도로 바꾸면 어떨까요?",
            rng.choice(
                (
                    "기존 확정안은 유지하고 그 금액일 경우도 예로 보여 주세요.",
                    "아직은 가정이에요. 방금 말씀하신 배분을 검토만 해 볼게요.",
                    "제안한 한도로 쓰면 뭐가 달라질지 알려 주세요. 변경은 보류요.",
                )
            ),
        ]
    kind = rng.choice(("trial", "trial", "decline", "adopt", "commit", "drop"))
    if kind == "commit":
        turns[-1] = f"정식으로 변경할게요. {proposed} 확정입니다."
    elif kind != "trial":
        turns.append("지금 비교한 수치로 수정할까요?")
        if kind == "drop":
            turns.append("그 변경안 폐기할게요. 제 원래 금액이 각각 어떻게 됐었죠?")
            return turns, {"intent": "recall", **start}
        if kind == "adopt":
            turns.append("방금 예로 든 액수를 실제 한도로 적용해 주세요.")
        else:
            turns.append("고치지 말고 비교할 수 있게 두 경우를 보여 주세요.")
    if kind in ("commit", "adopt"):
        return turns, {"intent": "change", **start, part: value}
    return turns, {"intent": "what_if", **start, "trial_" + part: value}


def withdrawal(rng):
    clauses, state = purpose_or_limit(rng)
    brand = rng.choice(("인텔", "AMD"))
    color = rng.choice(("화이트", "블랙"))
    p, q = rng.sample(COMPONENTS, 2)
    options = {
        "keep": (f"{p} 재사용할 겁니다.", [p]),
        "exclude": (f"{brand} 제품은 후보에서 빼요.", [brand]),
        "prefer": (f"색상은 {color} 쪽이 좋아요.", [color]),
    }
    include = rng.sample(list(options), rng.choice((2, 2, 3)))
    for key in include:
        text, state[key] = options[key]
        clauses.append(text)
    drop = rng.choice(include)
    action = rng.choice(("one", "one", "all", "swap", "recall"))
    erase = {
        "keep": rng.choice(
            (
                f"{p} 고장 났어요. 가져가기로 한 부품은 취소합니다.",
                "쓰던 건 전부 안 쓰는 걸로 바꿔요.",
                "이제 재활용할 건 하나도 없어요.",
            )
        ),
        "exclude": rng.choice(
            (
                "이제 제조사 제한을 풀겠습니다.",
                f"{brand}도 가능하니 제외 조건을 지워요.",
                "어느 회사 제품이든 후보에 넣으셔도 됩니다.",
            )
        ),
        "prefer": rng.choice(
            (
                "색은 아무래도 좋습니다. 색상 선호를 없애 주세요.",
                f"{color} 쪽이 좋다는 의견은 취소요.",
                "색상 조건은 빼고 갈게요.",
            )
        ),
    }
    change = {
        "keep": (f"부품은 대신 {q}만 이어 쓸게요.", [q]),
        "exclude": (
            "제외할 회사를 바꿀게요. 이제 {}만 제외합니다.",
            ["AMD" if brand == "인텔" else "인텔"],
        ),
        "prefer": ("색은 {} 쪽으로 정정할게요.", ["화이트" if color == "블랙" else "블랙"]),
    }
    if action == "all":
        # Retain any workload or spending limit while removing all selected optional constraints.
        last = " ".join(erase[key] for key in include)
        for key in include:
            del state[key]
    elif action == "swap":
        template, state[drop] = change[drop]
        last = template.format(*state[drop])
    else:
        last = (
            erase[drop]
            + " "
            + rng.choice(("나머진 유효해요.", "그 외엔 유지요.", "다른 건 그대로요."))
        )
        del state[drop]
    turns = [
        join(rng, *clauses),
        rng.choice(("변경할 점이 있을까요?", "적어 둔 조건을 확인하겠습니다.")),
        last,
    ]
    if action == "recall":
        turns.extend(("수정해 두었어요.", "수정하고 남은 조건을 정리해 주실래요?"))
        return turns, {"intent": "recall", **state}
    return turns, {"intent": "change", **state}


def preferences(rng):
    use, uses = workload(rng)
    part = rng.choice(("케이스", "CPU 쿨러", "파워", "메모리"))
    spoken = "램" if part == "메모리" else part
    form, label = rng.choice(
        (
            ("공간을 적게 차지하면 좋겠어요.", "소형"),
            ("되도록 작은 사이즈를 찾아요.", "소형"),
            ("아담한 크기로 부탁드립니다.", "소형"),
            ("전력 소모를 줄이고 싶어요.", "저전력"),
            ("불빛이 없는 게 좋아요.", "무조명"),
            ("밤에도 조용한 게 좋겠어요.", "저소음"),
        )
    )
    name = rng.choice(("업그레이드", "조립", "기억", "추천"))
    price = rng.randint(8, 47) * 10000
    if name == "기억":
        return [
            join(rng, use, form, f"쓰던 {spoken} 옮겨 씁니다."),
            "요청 사항 기록했어요.",
            rng.choice(
                ("제가 선호한 것과 재사용할 것 다시 알려 줘요.", "기록된 조건을 읽어 주실래요?")
            ),
        ], {"intent": "recall", "keep": [part], "uses": uses, "prefer": [label]}
    if name == "조립":
        budget = rng.randint(90, 288) * 10000
        return [join(rng, use, form, limit(rng, budget), "본체만 새로 맞추고 싶습니다.")], {
            "intent": "build",
            "scope": "tower",
            "budget_krw": budget,
            "uses": uses,
            "prefer": [label],
        }
    if name == "추천":
        return [
            join(rng, use, limit(rng, price)),
            "원하시는 제품이 있나요?",
            rng.choice(("화면 하나 골라 줘요.", "모니터 하나 소개해 주세요.")),
        ], {"intent": "recommend", "budget_krw": price, "items": ["모니터"], "uses": uses}
    keep = rng.choice(["SSD", "메인보드", "CPU"])
    return [
        join(rng, use, f"{spoken}만 교체하려고요.", f"{keep} 재활용하고요."),
        "전체 예산을 알려 주시겠어요?",
        limit(rng, price),
    ], {"intent": "upgrade", "uses": uses, "items": [part], "keep": [keep], "budget_krw": price}


def clarify(rng):
    use, uses = workload(rng)
    part = rng.choice(COMPONENTS)
    budget = rng.randint(95, 255) * 10000
    state = {"uses": uses}
    kind = rng.choice(("scope", "scope", "answer", "target", "usage", "budget"))
    if kind in ("scope", "answer"):
        entry = join(rng, use, limit(rng, budget), "조립 견적을 받아 볼게요.")
        first = rng.choice(
            (
                "아직 화면까지 살지 생각 중입니다.",
                "모니터 포함 여부는 다음에 알려 드릴게요.",
                "본체만 살지 일단 가족이랑 상의할래요.",
            )
        )
        turns = [entry, "모니터도 견적에 넣을까요?", first]
        state.update(intent="build", budget_krw=budget)
        if kind == "scope":
            state["ask"] = "scope"
        else:
            answer, state["scope"] = rng.choice(
                (
                    ("본체만 구입할게요.", "tower"),
                    ("화면까지 그 금액 안에 사야 합니다.", "with_monitor"),
                )
            )
            turns.extend(("범위가 어떻게 결정됐나요?", answer))
        return turns, state
    if kind == "usage":
        price = rng.randint(5, 54) * 10000
        return [join(rng, limit(rng, price), f"기존 {part}만 갈아 끼우려고 해요.")], {
            "intent": "upgrade",
            "budget_krw": price,
            "items": [part],
            "ask": "usage",
        }
    if kind == "budget":
        return [join(rng, use, f"지금 쓰는 {part} 대신 다른 제품으로 교체하려 합니다.")], {
            "intent": "upgrade",
            **state,
            "items": [part],
            "ask": "budget",
        }
    return [join(rng, use, limit(rng, budget), "제 상황에 맞는 걸 추천해 주실 수 있나요?")], {
        "intent": "recommend",
        **state,
        "budget_krw": budget,
        "ask": "target",
    }


def route(rng, intent):
    device = rng.choice(
        (*PARTS, "노트북", "키보드", "마우스", "도킹 스테이션", "조립 PC", "미니 PC")
    )
    use, _ = workload(rng)
    feature = rng.choice(("규격", "기본 구성품", "크기", "소비 전력", "무게"))
    opening = rng.choice(
        ("주문 전 질문입니다. ", "상세 페이지를 읽었는데요. ", "여쭤볼 게 있어요. ", "")
    )
    options = {
        "recommend": (
            f"{use} 초보자가 사기 편한 {device} 하나 짚어 주실래요?",
            f"{device} 살 건데 후보를 서너 개 골라 주세요. {use}",
        ),
        "compare": (
            f"사진에 나온 두 {device} 모델은 {feature} 면에서 뭐가 다른지요?",
            f"{device} A와 B 사이에 {feature} 차이가 꽤 있습니까?",
            f"어제 살펴본 {device} 신형 구형 둘의 {feature} 비교해 주세요.",
        ),
        "price": (
            f"{device} 기본형 대신 다른 옵션을 택할 때 붙는 금액이 있나요?",
            f"기존 주문에 {device} 추가하면 돈을 더 내야 하나요?",
            f"포장 방식에 따라 {device} 결제 총액이 달라지는지 궁금해요.",
            f"지금 {device} 기본 구성에 표시된 액수가 최종 판매가 맞을까요?",
        ),
        "spec": (
            f"기본형 {device}의 {feature} 정보가 알고 싶어요.",
            f"사진 속 {device} 제품의 {feature} 정보 어디에서 확인하면 돼요?",
        ),
        "compatibility": (
            f"현재 장비와 새 {device}의 연결 규격이 맞는지 검토 부탁해요.",
            f"새 {device} 모델이 이전 시스템에서 제대로 인식될까요?",
            f"구형 장비에도 이 {device} 제품을 붙여 쓸 수 있는지 걱정이에요.",
        ),
        "support": (
            f"이전에 구입한 {device} 고장 건인데요. 점검받을 때 추가 비용이 있나요?",
            f"{device} 결함으로 교환하려면 배송료도 제가 내는 건가요?",
            f"이번에 받은 {device} 파손 건으로 접수하는 절차 알려 주세요.",
        ),
        "stock": (
            f"그 {device} 매장에 남은 수량만 확인되면 바로 살게요.",
            f"지금 {device} 구매 가능한 재고가 몇 개 남았는지 알 수 있나요?",
            f"저번 주에 못 산 {device} 다음 입고 소식이 있나요?",
        ),
    }
    return [opening + rng.choice(options[intent])], {"intent": intent}


FAMILIES = {
    "reference": (340, reference),
    "decision": (140, decision),
    "amounts": (400, amounts),
    "revision": (320, revision),
    "withdrawal": (360, withdrawal),
    "preferences": (240, preferences),
    "clarify": (200, clarify),
}
