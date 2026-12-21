"""Sample fictional customer constraints, then render Korean training conversations.

These functions have no access to predictions, evaluation questions or model code.
All monetary values describe a customer's spending limits, never a seller's price.
"""

from scenarios import BOARD, CPU, GAMES, PAIRS, PARTS, WORK
from scenarios_v2 import hangul

COMPONENTS = ("SSD", "파워", "CPU 쿨러", "케이스", "메모리", "메인보드", "CPU")
STYLES = ("저소음", "화이트", "블랙", "소형", "저전력", "무조명")


def amount(rng, won):
    """Render a known training value, without parsing user or model text."""
    n, rest = divmod(won, 10000)
    if rest or n <= 0:
        raise ValueError("만원 단위의 양수만 사용합니다.")
    return rng.choice(
        (
            f"{n}만원",
            f"{n}만 원",
            f"{won:,}원",
            f"{won}원",
            f"{hangul(n)}만 원",
            f"{hangul(n)}만원",
        )
    )


def workload(rng):
    text, canonical = rng.choice(GAMES + [(w, w) for w in WORK])
    return rng.choice(
        (
            f"용도는 {text}입니다.",
            f"{text} 위주로 쓸 거예요.",
            f"주로 {text} 할 때 씁니다.",
            f"{text}용이에요.",
        )
    ), [canonical]


def join(rng, *clauses):
    return " ".join(rng.sample(clauses, len(clauses)))


def limit(rng, won):
    value = amount(rng, won)
    return rng.choice(
        (
            f"상한은 {value}입니다.",
            f"총 {value} 이내로요.",
            f"전부 해서 {value}까지요.",
            f"쓸 수 있는 돈은 {value} 정도예요.",
            f"예산 {value}.",
            f"{value} 넘기면 곤란해요.",
        )
    )


def components(rng):
    # Vary both the requested part and the presence of a known workload.
    part = rng.choice(COMPONENTS)
    budget = rng.randint(3, 49) * 10000
    cap = limit(rng, budget)
    use, uses = workload(rng)
    replace = rng.choice(
        (
            f"집에서 쓰던 PC의 {part} 교체하려고요.",
            f"업그레이드는 {part} 하나만 할게요.",
            f"지금 컴에서 {part}만 새 걸로 갈 수 있을까요?",
            f"{part} 교체 견적 부탁해요.",
            f"{part} 쪽만 업글하고 싶은데요.",
            f"쓰고 있는 {part} 대신 새 제품을 사려고요.",
        )
    )
    choose = rng.choice(
        (
            f"{part} 괜찮은 걸로 소개해 주시겠어요?",
            f"{part} 하나 추천 부탁합니다.",
            f"어떤 {part} 제품을 사면 좋을까요?",
            f"{part} 살 건데 뭐가 나을까요?",
        )
    )
    fields = {"items": [part], "budget_krw": budget}
    style = rng.choice(("replace", "select", "usage", "specify", "budget", "reuse"))
    if style == "usage":
        return [join(rng, replace, cap)], {"intent": "upgrade", **fields, "ask": "usage"}
    if style == "specify":
        return [join(rng, use, cap), "무엇을 찾으시나요?", choose], {
            "intent": "recommend",
            "uses": uses,
            **fields,
        }
    if style == "budget":
        question, answer = rng.choice(
            (
                ("얼마 선으로 볼까요?", cap),
                ("전체 한도를 만원 단위로 알려 주세요.", f"{budget // 10000}까지요."),
                ("비용은 어느 정도 생각하세요?", f"최대 {amount(rng, budget)}이요."),
            )
        )
        return [join(rng, use, replace), question, answer], {
            "intent": "upgrade",
            "uses": uses,
            **fields,
        }
    if style == "reuse":
        keep = rng.choice([p for p in COMPONENTS if p != part])
        return [
            join(rng, replace, cap),
            "기존에 갖고 계신 부품도 쓰시나요?",
            f"{keep} 재사용할게요. {use}",
        ], {"intent": "upgrade", "uses": uses, "keep": [keep], **fields}
    if style == "select":
        return [join(rng, choose, cap, use)], {"intent": "recommend", "uses": uses, **fields}
    return [join(rng, replace, use, cap)], {"intent": "upgrade", "uses": uses, **fields}


def assembly(rng):
    budget = rng.randint(55, 299) * 10000
    use, uses = workload(rng)
    scope = rng.choice(("tower", "with_monitor"))
    screen = rng.choice(("모니터", "디스플레이", "화면"))
    if scope == "tower":
        detail = rng.choice(
            (
                f"{screen} 비용은 따로 해결했으니 본체만요.",
                f"{screen}까지 살 필요는 없고 본체만 필요합니다.",
                f"이미 {screen} 구했으니 본체 값만 잡아 주세요.",
            )
        )
    else:
        detail = rng.choice(
            (
                f"{screen}도 같이 사야 해서 그 값까지 넣어 주세요.",
                f"본체와 {screen} 합산이에요.",
                f"{screen} 포함해서 계산 부탁드립니다.",
            )
        )
    request = rng.choice(
        (
            "새 컴 조립하려고요.",
            "조립식 데스크톱 견적 좀 부탁할게요.",
            "처음으로 PC 맞춰 봐요.",
            "조립 컴퓨터 구입 상담할게요.",
        )
    )
    cap = limit(rng, budget)
    fields = {"intent": "build", "budget_krw": budget, "scope": scope}
    if rng.randrange(4) == 0:
        return [join(rng, request, cap, detail)], {**fields, "ask": "usage"}
    if rng.choice((True, False)):
        return [join(rng, request, use, cap, detail)], {**fields, "uses": uses}
    return [join(rng, request, detail, use), "전체 한도가 얼마인가요?", cap], {
        **fields,
        "uses": uses,
    }


def decisions(rng):
    # The same pair of spending limits can be explored, adopted or discarded.
    gpu = rng.choice(("글카", "그래픽카드", "GPU"))
    total, other = (n * 10000 for n in rng.sample(range(110, 296), 2))
    card, alternative = (n * 10000 for n in rng.sample(range(25, 100), 2))
    scope = rng.choice(("total", "gpu", "both", "gpu_only"))
    current, proposed = {}, {}
    start, change = [], []
    if scope != "gpu_only":
        current["budget_krw"] = total
        start.append(limit(rng, total))
    if scope != "total" or rng.choice((True, False)):
        current["gpu_krw"] = card
        start.append(
            rng.choice(
                (
                    f"{gpu} 몫은 {amount(rng, card)}입니다.",
                    f"{gpu}에 잡은 돈은 최대 {amount(rng, card)} 정도예요.",
                )
            )
        )
    if scope in ("total", "both"):
        proposed["budget_krw"] = other
        change.append(f"전체 {amount(rng, other)}")
    if scope != "total":
        proposed["gpu_krw"] = alternative
        change.append(f"{gpu} {amount(rng, alternative)}")
    if rng.choice((True, False)):
        purpose, current["uses"] = workload(rng)
        start.append(purpose)
    initial = join(rng, *start)
    option = ", ".join(change)
    question = rng.choice(("다른 안도 살펴볼까요?", "한도를 바꾸시겠어요?", "더 보실 조건은요?"))
    trial = rng.choice(
        (
            f"원래대로 두고 {option}인 경우만 가볍게 비교해 볼게요.",
            f"{option}까지 가능하다고 치면 견적이 어떻게 나올까요?",
            f"확정은 보류하고 {option}일 때를 잠깐 보고 싶습니다.",
        )
    )
    turns = [initial, question, trial]
    action = rng.choice(("try", "suggest", "revise", "adopt", "recall", "hold"))
    if action == "suggest":
        turns = [
            initial,
            f"{option} 쪽으로 조정하면 어떨까요?",
            rng.choice(
                (
                    "그렇게 가정한 견적도 보고 결정할게요.",
                    "기존 안은 남겨 두고 예시로만 한번 볼까요?",
                    "그 액수라면 어떻게 달라지죠? 일단 비교만요.",
                )
            ),
        ]
    if action == "hold":
        turns.extend(
            [
                "금액을 그렇게 수정할까요?",
                rng.choice(
                    (
                        "아직 결정 안 했어요. 가정한 상태로만 보여 주세요.",
                        "바로 바꾸진 말고 가능성만 검토해 보고 싶어요.",
                    )
                ),
            ]
        )
    if action in ("try", "suggest", "hold"):
        tentative = {"trial_" + key: value for key, value in proposed.items()}
        return turns, {"intent": "what_if", **current, **tentative}
    if action == "revise":
        turns[-1] = rng.choice(
            (
                f"검토 끝났습니다. {option}으로 수정해 주세요.",
                f"기존 금액을 고칩니다. {option} 확정이에요.",
                f"최종 결정은 {option}입니다. 이대로 바꾸죠.",
            )
        )
    else:
        turns.append("비교한 금액으로 변경할까요?")
        if action == "recall":
            turns.append(
                rng.choice(
                    (
                        "비교는 끝났어요. 처음 정해 둔 금액을 다시 알려 주세요.",
                        "가정했던 건 취소할게요. 원래 한도가 얼마였는지 궁금해요.",
                    )
                )
            )
            return turns, {"intent": "recall", **current}
        turns.append(
            rng.choice(
                (
                    "네, 방금 계산한 한도로 수정 확정할게요.",
                    "방금 비교한 액수로 한도를 변경해 주세요.",
                )
            )
        )
    return turns, {"intent": "change", **current, **proposed}


def withdrawals(rng):
    part, spare = rng.sample(PARTS, 2)
    style = rng.choice(STYLES)
    brand = rng.choice(("인텔", "AMD"))
    purpose, uses = workload(rng)
    budget = rng.randint(65, 280) * 10000
    fields = {"intent": "change"}
    context = []
    if rng.choice((True, False)):
        context.append(purpose)
        fields["uses"] = uses
    if not context or rng.choice((True, False)):
        context.append(limit(rng, budget))
        fields["budget_krw"] = budget
    action = rng.choice(("both", "one", "drop", "style", "brand", "recall", "scope"))
    if action in ("both", "one", "recall"):
        initial = rng.choice(
            (
                f"{part}하고 {spare} 둘 다 재사용합니다.",
                f"가지고 있는 {part}, {spare} 두 개는 그대로 쓸게요.",
            )
        )
        if action == "recall":
            fields.update(intent="recall", keep=[part, spare])
            last = rng.choice(
                (
                    "제 부품 중 다시 쓰기로 한 목록이 어떻게 되죠?",
                    "제가 뭘 보유하고 있다고 했는지 짚어 주세요.",
                )
            )
        elif action == "one":
            fields["keep"] = [spare]
            last = rng.choice(
                (
                    f"{part} 쪽은 못 쓰겠네요. 나머지 하나만 재활용해 주세요.",
                    f"하나 정정할게요. {spare}만 이어 씁니다.",
                )
            )
        else:
            last = rng.choice(
                (
                    "둘 다 처분해서 재활용은 전부 취소할게요.",
                    "이전 부품이 다 망가졌어요. 재사용 목록을 비워 주세요.",
                )
            )
    elif action == "drop":
        initial = f"{part} 하나만 재활용할 생각이에요."
        last = rng.choice(
            (
                f"{part} 상태가 안 좋아서 그냥 재사용 없이 갈래요.",
                "다시 쓴다는 말은 취소요. 남겨 둘 게 없어요.",
            )
        )
    elif action == "scope":
        initial = "모니터까지 새로 준비해야 합니다."
        last = rng.choice(
            (
                "모니터는 따로 구했어요. 본체 가격만 넣는 걸로 변경이요.",
                "화면도 산다는 건 취소할게요. 본체로만 정정해 주세요.",
            )
        )
        fields["scope"] = "tower"
    else:
        initial = f"{brand} 제품은 제외하고 {style} 쪽을 선호합니다."
        if action == "brand":
            last = rng.choice(
                (
                    "제조사는 이제 아무 데나 괜찮아요. 나머지 취향은 그대로요.",
                    f"{brand}도 후보에 넣어도 됩니다. {style} 선호는 유지할게요.",
                )
            )
            fields["prefer"] = [style]
        else:
            last = rng.choice(
                (
                    f"{style} 조건만 지울게요. 제조사 제한은 유지합니다.",
                    f"취향은 신경 안 쓰셔도 돼요. {brand}만 빼 주세요.",
                )
            )
            fields["exclude"] = [brand]
    reply = rng.choice(
        ("다른 요청도 있으세요?", "지금까지 말씀 주신 조건으로 볼까요?", "일단 적어 뒀습니다.")
    )
    return [join(rng, *context, initial), reply, last], fields


def clarify(rng):
    # Vary the missing constraint, including conversations that resolve it.
    purpose, uses = workload(rng)
    item = rng.choice(COMPONENTS)
    resolution = rng.choice(("FHD", "QHD", "4K"))
    style = rng.choice(STYLES)
    kind = rng.choice(("scope", "budget", "target", "gpu", "upgrade", "usage", "answered"))
    cap = (rng.randint(70, 279) if kind == "scope" else rng.randint(5, 59)) * 10000
    budget = limit(rng, cap)
    fields = {"intent": "build", "uses": uses}
    pc = rng.choice(
        (
            "데스크톱 조립 견적을 받을게요.",
            "새 PC를 맞추고 싶습니다.",
            "새로 쓸 조립 컴퓨터 알아봅니다.",
        )
    )
    if kind == "scope":
        question = rng.choice(
            (
                "모니터까지 필요한지는 생각 중이에요.",
                "화면 구입비를 여기에 포함할지는 아직 결정을 못 했습니다.",
                "본체만인지 화면까지인지는 가족이랑 상의해 봐야 해요.",
            )
        )
        turns = [join(rng, purpose, budget, pc), "화면도 새로 필요하세요?", question]
        if rng.choice((True, False)):
            turns = [join(rng, purpose, pc, budget, question)]
        return turns, {**fields, "budget_krw": cap, "ask": "scope"}
    if kind == "budget":
        reply = rng.choice(
            (
                "비용은 더 고민해 봐야 합니다.",
                "정해 둔 상한이 아직 없습니다.",
                "얼마를 쓸지는 미정이에요.",
            )
        )
        return [join(rng, pc, purpose, f"{style} 선호해요."), "총 예산은요?", reply], {
            **fields,
            "prefer": [style],
            "ask": "budget",
        }
    if kind in ("usage", "upgrade"):
        request = rng.choice(
            (f"기존 PC에서 {item}만 업그레이드하려고 해요.", f"{item} 교체 상담받고 싶어요.")
        )
        fields.update(intent="upgrade", items=[item])
        if kind == "usage":
            del fields["uses"]
            return [join(rng, request, budget, f"{style} 쪽이 좋아요.")], {
                **fields,
                "budget_krw": cap,
                "prefer": [style],
                "ask": "usage",
            }
        return [join(rng, purpose, request)], {**fields, "ask": "budget"}
    fields["intent"] = "recommend"
    if kind == "gpu":
        request = rng.choice(
            (
                "글카 제품 추천해 주세요.",
                "그래픽카드 어떤 모델이 좋을까요?",
                "GPU 하나만 골라 주시죠.",
            )
        )
        return [
            join(rng, request, purpose),
            "사용 환경과 한도는요?",
            f"{resolution} 화면이고 쓸 금액은 아직 몰라요.",
        ], {**fields, "resolution": resolution, "items": ["그래픽카드"], "ask": "budget"}
    request = rng.choice(
        (
            "저한테 맞는 걸 추천해 주세요.",
            "부품을 하나 권해 주세요.",
            "뭘 구입하면 좋을지 골라 주실 수 있나요?",
        )
    )
    turns = [join(rng, request, purpose)]
    if rng.choice((True, False)):
        turns[0] += " " + budget
        fields["budget_krw"] = cap
    if kind == "target":
        return turns, {**fields, "ask": "target"}
    item = rng.choice((*COMPONENTS, "모니터"))
    turns.extend(["어떤 제품을 찾으세요?", f"{item} 한 개만 보고 있어요."])
    fields["items"] = [item]
    if "budget_krw" not in fields:
        fields["ask"] = "budget"
    return turns, fields


def references(rng):
    # Candidate order belongs to the dialogue, not to any fixed product name.
    kind = rng.choice(("ambiguous", "price", "compatibility", "stock", "scenario", "compare"))
    is_cpu = kind == "compatibility" or (kind != "scenario" and rng.choice((True, False)))
    pair = rng.sample(CPU if is_cpu else rng.choice(PAIRS), 2)
    name = rng.choice(("CPU", "프로세서")) if is_cpu else rng.choice(("그래픽카드", "글카"))
    start = rng.choice(
        (
            f"{name} 후보를 두 개로 좁혀 볼까요?",
            f"{name} 두 가지 보고 싶어요.",
            f"구매할 {name} 두 모델 추천 부탁해요.",
        )
    )
    fields = {}
    if rng.choice((True, False)):
        purpose, fields["uses"] = workload(rng)
        start = join(rng, purpose, start)
    reply = f"순서대로 {pair[0]}, {pair[1]}입니다."
    i = rng.randrange(2)
    which = rng.choice((("첫 번째", "두 번째"), ("앞쪽", "뒤쪽"), ("1번", "2번")))[i]
    if kind == "ambiguous":
        last = rng.choice(
            (
                "그거로 할까 해요.",
                "그 제품으로 결정할래요.",
                "그쪽 물건에 대해 더 알려 주시겠어요?",
                "그거 지금 얼마죠?",
            )
        )
        return [start, reply, last], {"intent": "unclear", **fields, "ask": "reference"}
    fields["items"] = [pair[i]]
    if kind == "price":
        last = rng.choice(
            (
                f"{which} 가격만 확인할 수 있어요?",
                f"{which} 제품은 얼마인가요?",
                f"{which} 모델 시세가 궁금해요. 제 한도는 미정이고요.",
            )
        )
    elif kind == "stock":
        last = rng.choice((f"{which} 제품은 재고가 있을까요?", f"{which} 모델 입고됐습니까?"))
    elif kind == "compatibility":
        board = rng.choice(BOARD)
        fields["items"].append(board)
        last = rng.choice(
            (
                f"{which} 제품이 {board} 보드에 맞나요?",
                f"{which} CPU하고 {board} 조합으로 호환되는지 봐 주세요.",
            )
        )
    elif kind == "scenario":
        fields["resolution"] = rng.choice(("FHD", "QHD", "4K"))
        last = f"{which} 모델을 쓴다고 가정하면 {fields['resolution']}에서 어떨까요?"
        kind = "what_if"
    else:
        fields["items"] = pair
        last = rng.choice(
            ("두 가지가 어떤 차이인지 설명 부탁드려요.", "그 둘의 장단점을 비교해 주시겠어요?")
        )
    return [start, reply, last], {"intent": kind, **fields}


# Counts are sampling budgets for synthetic data only.
FAMILIES = {
    "component": (420, components),
    "assembly": (220, assembly),
    "decision": (360, decisions),
    "withdrawal": (260, withdrawals),
    "clarify": (300, clarify),
    "reference": (240, references),
}
