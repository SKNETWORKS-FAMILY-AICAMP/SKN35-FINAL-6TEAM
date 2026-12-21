"""Fictional training conversations rendered from sampled constraints only."""

from scenarios import BOARD, CPU, GAMES, PAIRS, PARTS, PREF
from scenarios_v3 import COMPONENTS, amount, join, limit, workload


def route(rng, intent):
    device = rng.choice((*PARTS, "노트북", "마우스", "키보드", "조립 본체", "외장 하드", "미니 PC"))
    use, _ = workload(rng)
    greeting = rng.choice(
        ("저기요, ", "제품을 살펴보다가 여쭤봅니다. ", "혹시 ", "문의드려요. ", "", "")
    )
    requests = {
        "recommend": (
            f"{device} 고르기가 어렵네요. {use} 어떤 게 괜찮을지 봐 주세요.",
            f"{use} 적당한 {device} 추천해 주실래요?",
            f"입문자가 사기 좋은 {device} 뭐가 있죠?",
            f"{device} 구매하려는데 예산에 맞는 걸 골라 주실 수 있어요?",
            f"{use} {device} 중에 무난한 제품 하나만 알려 주시죠.",
            f"{device} 바꾸려는데 요즘 어떤 걸 많이 권하나요?",
        ),
        "compare": (
            f"두 {device} 모델이 가격은 같은데 어느 부분이 달라요?",
            f"두 버전의 {device} 중 성능이 앞서는 건 뭔지 궁금해요.",
            f"이 {device} 기본판과 상위판 사양을 표로 비교 부탁드려요.",
            f"{device} 두 종류가 있던데 서로 장단점이 뭔지요?",
            f"{device} 후보 A랑 B 중 어느 쪽이 전기를 덜 먹어요?",
            f"{device} 이번 버전이 이전 것보다 나아진 부분이 있나요?",
            f"이쪽 {device}하고 저쪽 제품 가격 차이가 얼마나 나요?",
        ),
        "price": (
            f"{device} 하나 더 사면 돈이 얼마나 추가되나요?",
            f"옵션에서 이 {device}만 따로 고르면 결제 금액이 궁금합니다.",
            f"{device} 두 개에 배송비까지 다 해서 비용이 어떻게 돼요?",
            f"지금 보고 있는 {device} 할인된 가격 좀 불러 주세요.",
            f"기본 {device} 상품의 세금 포함 금액 알려 주세요.",
            f"재고 있다면 이 {device}를 얼마에 살 수 있죠?",
            f"{device} 단품 구입 비용을 먼저 확인하고 싶습니다.",
        ),
        "compatibility": (
            f"제가 쓰는 장비에 이 {device}도 같이 쓸 수 있는 조합인가요?",
            f"기존 주변 기기랑 새 {device} 규격이 서로 맞을지 봐 주세요.",
            f"장바구니의 제품이랑 {device} 같이 연결해도 문제없을까요?",
            f"호환 목록에 이 {device} 모델도 들어가 있는지 확인 부탁해요.",
            f"이 {device}에서 보유 장치가 정상 인식될지 궁금합니다.",
            f"설치 전에 이 {device}하고 기존 시스템 사이에 호환 이슈가 있을지요?",
        ),
        "spec": (
            f"{device} 어떤 부속품이 기본으로 따라오죠?",
            f"해당 {device}의 정확한 모델명이랑 규격을 확인해 주세요.",
            f"이 {device} 기본형 치수는 어디에 나와 있나요?",
            f"{device} 이거 소비 전력은 얼마나 되는지요?",
            f"상세 페이지의 {device} 제품 사양 좀 설명해 주세요.",
            f"이번에 나온 {device} 무게가 얼마나 되나요?",
            f"{device} 단품 포장에 들어 있는 구성품이 무엇인지요?",
        ),
        "stock": (
            f"저 {device} 주문하려고 하는데 매장에 바로 꺼내 줄 물량 있나요?",
            f"혹시 이 {device}는 벌써 다 나갔을까요?",
            f"{device} 같은 모델로 세 개 필요합니다. 남아 있나요?",
            f"할인 중인 {device} 아직 수량 여유 있어요?",
            f"그 {device} 주문 가능한 날짜가 언제예요? 재입고 기다리는 중이에요.",
            f"{device} 물건이 언제 다시 들어올 예정인지 궁금해요.",
        ),
        "support": (
            f"여기서 산 {device} 고장 나면 보증 처리는 어디서 해 줘요?",
            f"{device}가 또 안 돼서요. 수리비 견적은 어디에 의뢰할까요?",
            f"새 {device} 불량이 의심돼요. 교환 방법이 궁금해요.",
            f"작동을 멈춘 {device} 점검받는 데 며칠 걸리나요?",
            f"{device} AS 신청한 뒤에 택배는 어떻게 보내죠?",
            f"배송받은 {device} 파손 때문에 반품 접수하고 싶습니다.",
            f"사용 중에 {device} 오류가 나요. 보증 수리도 비용이 드나요?",
        ),
    }
    return [greeting + rng.choice(requests[intent])], {"intent": intent}


def scope(rng):
    value = rng.randint(78, 299) * 10000
    use, uses = workload(rng)
    screen = rng.choice(("모니터", "화면", "디스플레이"))
    tower = rng.choice(("본체", "컴퓨터 본체", "PC 본체"))
    request = rng.choice(
        (
            "조립할 생각이 있어요.",
            "새 데스크톱 견적 원해요.",
            "컴퓨터 새로 장만하려고 합니다.",
            "조립 컴을 한 대 구해요.",
        )
    )
    target = {"intent": "build", "budget_krw": value}
    clauses = [request, limit(rng, value)]
    choice = rng.choice(("tower", "tower", "with_monitor", "missing"))
    if choice == "missing" or rng.randrange(4):
        clauses.append(use)
        target["uses"] = uses
    else:
        target["ask"] = "usage"
    if choice == "missing":
        target["ask"] = "scope"
        last = rng.choice(
            (
                f"{screen} 구매는 아직 고민하고 있어요.",
                f"{tower}만 살지 {screen}도 살지 모르겠네요.",
                f"{screen}도 넣는지는 정하지 못했어요.",
            )
        )
    else:
        target["scope"] = choice
        if choice == "tower":
            last = rng.choice(
                (
                    f"{screen} 값은 제외해요. {tower}만 요청합니다.",
                    f"집에 {screen} 있으니 그건 빼 주시고요.",
                    f"{tower} 외에는 사지 않아요.",
                    f"{screen} 따로 결제했으니까 이번엔 {tower}만 보면 됩니다.",
                    f"이미 {screen} 받아서 그 비용은 넣지 마세요.",
                )
            )
        else:
            last = rng.choice(
                (
                    f"{tower}랑 {screen} 둘 다 그 안에서 해결해요.",
                    f"{screen}까지 사야 하니 비용에 포함할게요.",
                    f"{screen} 구입비도 전체 한도에 들어가요.",
                )
            )
    if rng.randrange(2):
        return [join(rng, *clauses), "구매 범위를 알려 주세요.", last], target
    return [join(rng, *clauses, last)], target


def conditions(rng):
    """An explicit withdrawal may leave no optional keys at all."""
    part, second = rng.sample(COMPONENTS, 2)
    style, pref = rng.choice(PREF)
    brand = rng.choice(("AMD", "인텔"))
    state = {}
    history = []
    if rng.randrange(2):
        use, state["uses"] = workload(rng)
        history.append(use)
    if rng.randrange(2):
        state["budget_krw"] = rng.randint(90, 285) * 10000
        history.append(limit(rng, state["budget_krw"]))
    kind = rng.choice(("empty", "single", "pair", "style", "brand", "screen", "all", "lookback"))
    if kind in ("pair", "lookback"):
        history.append(f"쓰고 있던 {part}하고 {second} 두 개를 옮겨 쓸 거예요.")
        if kind == "lookback":
            state["keep"] = [part, second]
            end = rng.choice(
                (
                    "재사용한다고 먼저 얘기한 것들 다시 불러 주세요.",
                    "그중 제가 가지고 오는 부품 이름이 뭐였죠?",
                )
            )
        else:
            state["keep"] = [part]
            end = f"{second}만 재사용 목록에서 빼 주실래요? 나머지는 씁니다."
    elif kind == "screen":
        history.append(f"모니터도 같이 구입하고 {part} 재활용합니다.")
        state.update(scope="tower", keep=[part])
        end = rng.choice(
            (
                "모니터 빌려서 본체로만 수정할게요. 부품은 챙겨 옵니다.",
                "화면은 견적에서 제외로 바꾸죠. 나머지는 그대로입니다.",
            )
        )
    elif kind in ("style", "brand", "all"):
        history.extend(
            (style + ".", f"{brand} 제품은 후보에서 제외요.", f"{part} 재사용 예정입니다.")
        )
        state["keep"] = [part]
        if kind == "style":
            state["exclude"] = [brand]
            end = rng.choice(
                (
                    f"{pref} 선호만 없던 걸로 하고 다른 조건은 유지해요.",
                    "취향 조건은 지울게요. 브랜드 제한과 재활용은 그대로 둬요.",
                )
            )
        elif kind == "brand":
            state["prefer"] = [pref]
            end = f"{brand}도 허용할게요. 다른 조건은 바꾸지 마세요."
        else:
            end = "브랜드나 취향은 다 없었던 걸로요. 기존 부품은 여전히 쓰겠습니다."
    else:
        history.append(f"기존 {part} 하나를 다시 쓰는 쪽으로 생각합니다.")
        if kind == "empty":
            end = rng.choice(
                (
                    "전부 새로 장만할래요. 가져갈 부품은 없어요.",
                    "고장이 나서 못 옮겨요. 다시 쓰는 부품은 없는 걸로 정정해요.",
                    f"{part} 재활용 얘기 취소할게요.",
                )
            )
        else:
            state["keep"] = [second]
            end = f"그거 대신 {second}만 옮기는 것으로 수정합니다."
    return [join(rng, *history), rng.choice(("확인했습니다.", "이 조건으로 할까요?")), end], {
        "intent": "recall" if kind == "lookback" else "change",
        **state,
    }


def proposal(rng):
    # Always retain committed values while a customer is deciding.
    total, proposed = (n * 10000 for n in rng.sample(range(106, 295), 2))
    card, proposed_card = (n * 10000 for n in rng.sample(range(30, 98), 2))
    gpu = rng.choice(("그래픽카드", "글카", "GPU"))
    mode = rng.choice(("total", "total", "total_only", "gpu", "gpu_only", "both"))
    start, option, before, delta = [], [], {}, {}
    if mode != "gpu_only":
        start.append(limit(rng, total))
        before["budget_krw"] = total
    else:
        start.append(
            rng.choice(
                (
                    "전부 합산한 액수는 미정이에요.",
                    "전체 상한을 두진 않았어요.",
                    "전체 비용은 나중에 정하겠습니다.",
                )
            )
        )
    if mode != "total_only":
        start.append(f"{gpu} 한도로 {amount(rng, card)} 생각하고 있죠.")
        before["gpu_krw"] = card
    if rng.randrange(2):
        use, before["uses"] = workload(rng)
        start.append(use)
    if mode not in ("gpu", "gpu_only"):
        option.append(f"총액 {amount(rng, proposed)}")
        delta["budget_krw"] = proposed
    if mode in ("gpu", "gpu_only", "both"):
        option.append(f"{gpu}에 {amount(rng, proposed_card)}")
        delta["gpu_krw"] = proposed_card
    revised = ", ".join(option)
    action = rng.choice(("preview", "consider", "preview", "adopt", "original", "edit"))
    initial = join(rng, *start)
    if action == "edit":
        return [initial, "변경할 부분이 있을까요?", f"{revised}까지 쓰는 걸로 최종 수정할게요."], {
            "intent": "change",
            **before,
            **delta,
        }
    if rng.randrange(2):
        turns = [
            initial,
            f"{revised} 기준으로 바꿀까요?",
            rng.choice(
                (
                    "얼마나 달라질지 먼저 볼게요. 아직 신청은 보류합니다.",
                    "참고할 수 있게 그 경우도 계산만 해 보죠.",
                    "비교용 시안만 요청할게요. 지금 안은 남겨 두세요.",
                )
            ),
        ]
    else:
        turns = [
            initial,
            "다른 상황도 확인하실래요?",
            rng.choice(
                (
                    f"{revised}인 경우에도 견적이 성립하는지요?",
                    f"방금 조건은 유지하면서 {revised}까지 가능할 때의 예시도 보고 싶어요.",
                    f"{revised}이라고 치죠. 어떻게 달라지는지 궁금하네요.",
                    f"일단 {revised}인 가상 견적도 한 부 보고 싶어요.",
                )
            ),
        ]
    if action != "preview":
        turns.append("그럼 방금 금액으로 한도를 고칠까요?")
        if action == "original":
            turns.append("검토한 안은 무시해요. 처음 설정한 액수가 궁금합니다.")
            return turns, {"intent": "recall", **before}
        if action == "adopt":
            turns.append("좋아요. 비교한 안의 금액으로 변경 확정합니다.")
            return turns, {"intent": "change", **before, **delta}
        turns.append("기존 안에 손대지 말고 시뮬레이션만 부탁해요.")
    return turns, {"intent": "what_if", **before, **{"trial_" + k: v for k, v in delta.items()}}


def clarify(rng):
    item = rng.choice(COMPONENTS)
    purpose, uses = workload(rng)
    screen = rng.choice(("FHD", "QHD", "4K"))
    mark, label = rng.choice(PREF)
    kind = rng.choice(("gpu", "usage", "usage", "budget", "target", "full", "answered"))
    value = rng.randint(4, 47) * 10000
    cap = limit(rng, value)
    if kind == "gpu":
        ask = rng.choice(
            (
                "그래픽카드 하나 집어 주시죠.",
                "글카로는 어떤 걸 권하시겠어요?",
                "GPU 고르기 힘드네요. 추천 부탁합니다.",
            )
        )
        return [
            join(rng, purpose, ask),
            "원하는 사양하고 예산은요?",
            f"{screen}에서 쓸 거예요. 얼마를 쓸지는 미정입니다.",
        ], {
            "intent": "recommend",
            "uses": uses,
            "resolution": screen,
            "items": ["그래픽카드"],
            "ask": "budget",
        }
    if kind == "target":
        request = rng.choice(
            (
                "막연한데 어울리는 걸 한 가지 추천해 주실래요?",
                "뭘 사면 좋을지 조언 부탁합니다.",
                "부품 하나 골라 주셨으면 해요.",
            )
        )
        return [join(rng, request, purpose, cap)], {
            "intent": "recommend",
            "uses": uses,
            "budget_krw": value,
            "ask": "target",
        }
    change = rng.choice(
        (
            f"쓰던 컴퓨터에서 {item} 교체만 원합니다.",
            f"{item}만 업그레이드할 겁니다.",
            f"지금 달려 있는 {item} 대신 새 걸로 바꾸려고요.",
        )
    )
    if kind == "budget":
        return [join(rng, change, purpose, mark + ".")], {
            "intent": "upgrade",
            "uses": uses,
            "items": [item],
            "prefer": [label],
            "ask": "budget",
        }
    if kind == "full":
        return [join(rng, cap, purpose), "뭐가 필요하세요?", f"{item} 한 개 추천해 주실래요?"], {
            "intent": "recommend",
            "budget_krw": value,
            "items": [item],
            "uses": uses,
        }
    turns = [join(rng, change, cap, mark + ".")]
    fields = {"intent": "upgrade", "items": [item], "budget_krw": value, "prefer": [label]}
    if kind == "usage":
        fields["ask"] = "usage"
    else:
        turns.extend(("어떤 작업을 주로 하나요?", purpose))
        fields["uses"] = uses
    return turns, fields


def candidates(rng):
    # Randomize which model comes first and which one is referenced.
    cpu = rng.choice(CPU)
    board = rng.choice(BOARD)
    purpose, uses = workload(rng)
    extra = {"uses": uses} if rng.randrange(2) else {}
    context = purpose + " " if extra else ""
    kind = rng.choice(("board", "pair", "unclear", "unclear", "approve", "query", "compare"))
    if kind == "board":
        first, second = rng.sample([cpu, board], 2)
        return [
            context
            + rng.choice(
                (
                    f"{first} 모델하고 {second} 연결해서 써도 되는 조합인가요?",
                    f"{first} 및 {second} 호환되는지부터 확인해 주시죠.",
                    f"{first}에 {second} 조립 가능 여부를 봐 주세요.",
                )
            )
        ], {"intent": "compatibility", "items": [first, second], **extra}
    if kind == "approve":
        cap = rng.randint(113, 283) * 10000
        return [
            context + limit(rng, cap),
            "추천 견적을 하나 보내 드렸습니다.",
            rng.choice(
                (
                    "제안한 대로 하기로 마음먹었어요.",
                    "네, 보내신 안이 좋네요. 그 안으로 갈게요.",
                    "다 봤습니다. 그 조합으로 선택하죠.",
                )
            ),
        ], {"intent": "accept", "budget_krw": cap, **extra}
    pair = rng.sample(CPU if kind == "pair" or rng.randrange(2) else rng.choice(PAIRS), 2)
    first = rng.choice(
        (
            "두 제품을 먼저 보고 싶어요.",
            "구입 후보를 두 가지 제안해 주세요.",
            "추천하실 두 모델부터 들어볼게요.",
            "어제 본 두 제품 목록 있죠?",
        )
    )
    turns = [context + first, f"1안은 {pair[0]}, 2안은 {pair[1]}입니다."]
    if kind == "unclear":
        turns.append(
            rng.choice(
                (
                    "저게 마음에 드는데 그걸로 결정할게요.",
                    "그것의 규격을 알려 주세요.",
                    "그쪽 모델 얼마에 나오죠?",
                    "그 제품은 살 수 있는 상태인가요?",
                    "제가 보던 걸로 할게요.",
                )
            )
        )
        return turns, {"intent": "unclear", "ask": "reference", **extra}
    if kind == "compare":
        turns.append(
            rng.choice(
                (
                    "장단점이 서로 어떻게 갈리는지요?",
                    "두 개 비교 좀 부탁합니다.",
                    "둘 중 어느 쪽의 성능이 더 나을까요?",
                )
            )
        )
        return turns, {"intent": "compare", "items": pair, **extra}
    i = rng.randrange(2)
    ref = rng.choice((("처음에", "나중에"), ("먼저", "뒤에")))[i] + " 말씀하신 제품"
    if kind == "pair":
        if rng.randrange(2):
            turns.append(f"{board} 보드에 {ref} 끼워도 호환이 될지요?")
            items = [board, pair[i]]
        else:
            turns.append(f"{ref}하고 {board} 보드가 호환되나요?")
            items = [pair[i], board]
        return turns, {"intent": "compatibility", "items": items, **extra}
    intent, question = rng.choice(
        (
            ("spec", "기본 사양은 어떻게 되나요?"),
            ("stock", "재입고 날짜는 나왔나요?"),
            ("price", "금액은 얼마죠?"),
        )
    )
    turns.append(f"{ref} {question}")
    return turns, {"intent": intent, "items": [pair[i]], **extra}


def service(rng):
    """A request for product information need not include any purchasing constraints."""
    item = rng.choice((*rng.choice(PAIRS), *CPU, *BOARD, *COMPONENTS, "모니터"))
    kind = rng.choice(("price", "stock", "support", "support", "spec"))
    request = rng.choice(
        {
            "price": (
                f"{item} 두 개를 사면 얼마나 나오는지 계산이 될까요?",
                f"{item} 지금 구매하려면 얼마를 준비해 가야 하나요?",
                f"{item} 사는 비용을 먼저 들어 보고 한도를 잡으려고요.",
                f"다른 건 됐고 {item} 오늘 판매 가격이 어떻게 되죠?",
            ),
            "stock": (
                f"{item} 구입하려면 재입고를 기다려야 하는지요?",
                f"여기 {item} 살 수 있는 수량이 남아 있나요?",
                f"{item} 하나라도 남아 있으면 알려 주시겠어요?",
            ),
            "support": (
                f"{item} 고장으로 수리 맡길 때 접수할 곳이 어딘가요?",
                f"{item} 점검을 맡겼는데 AS 내역은 어떻게 볼 수 있나요?",
                f"{item} 불량 판정이 났습니다. 교환하려면 뭐가 필요한가요?",
                f"구매한 {item} 작동이 이상해서 보증 수리 절차를 알고 싶어요.",
                f"쓰던 {item} 수리도 돈을 내야 하나요?",
            ),
            "spec": (
                f"{item} 기본 구성에 어떤 부속품이 들어가는지요?",
                f"{item} 규격과 스펙을 읽어 주시겠어요?",
                f"{item} 기본 사양부터 알고 싶습니다.",
            ),
        }[kind]
    )
    fields = {"intent": kind, "items": [item]}
    if kind != "support" and rng.randrange(2):
        use, fields["uses"] = workload(rng)
        return [use, "어떤 문의이신가요?", request], fields
    return [request], fields


def display(rng):
    res = rng.choice(("FHD", "QHD", "4K"))
    hz, fps = rng.sample((60, 75, 90, 100, 120, 144, 165, 180, 240), 2)
    game, full = rng.choice(GAMES)
    budget = rng.randint(119, 299) * 10000
    screen = rng.choice(
        (
            f"{res}에 화면 주사율은 {hz}헤르츠예요.",
            f"현재 {res} {hz}Hz로 씁니다.",
            f"모니터 설정은 {hz}Hz, {res}입니다.",
        )
    )
    purpose = rng.choice((f"{game} 할 겁니다.", f"주로 {game}용이에요."))
    fields = {
        "intent": "build",
        "uses": [full],
        "resolution": res,
        "hz": hz,
        "budget_krw": budget,
        "scope": "tower",
    }
    clauses = ["조립 본체만 주문할래요.", limit(rng, budget), purpose]
    if rng.randrange(2):
        fields["fps"] = fps
        clauses.append(f"목표는 {fps}프레임입니다.")
    if rng.randrange(2):
        return [join(rng, *clauses), "화면 설정도 알려 주세요.", screen], fields
    return [join(rng, *clauses, screen)], fields


FAMILIES = {
    "scope": (300, scope),
    "proposal": (280, proposal),
    "conditions": (280, conditions),
    "clarify": (240, clarify),
    "candidates": (230, candidates),
    "service": (200, service),
    "display": (150, display),
}
ROUTE_PER_INTENT = 60
