"""Fictional V2 training proposals. Monetary amounts are customer constraints only."""

from scenarios import GAMES, PAIRS, PARTS, PREF, WORK

QUOTAS = {
    "no-use": 300,
    "ask": 200,
    "allocation": 200,
    "money": 150,
    "reference": 150,
    "preference": 150,
    "display": 100,
    "component": 100,
}


def hangul(n):
    """Read a positive number of 만원 units below 10,000."""
    digits = "영일이삼사오육칠팔구"
    result = ""
    for unit, name in [(1000, "천"), (100, "백"), (10, "십"), (1, "")]:
        part, n = divmod(n, unit)
        if part:
            result += ("" if part == 1 and name else digits[part]) + name
    return result


def proposals(rng):
    """One pass interleaves the eight families so no single template fills a quota."""
    pick = rng.choice

    def say(*choices):
        return pick(choices)

    def price(n):
        return say(f"{n}만원", f"{n}만 원", f"{n * 10000:,}원", f"{hangul(n)}만 원")

    def sample(topic, intent, *turns, **fields):
        return topic, turns, dict(intent=intent, **fields)

    a, b = rng.sample(range(122, 284), 2)
    c, d = rng.sample(range(29, 97), 2)
    x, y, u, v = map(price, (a, b, c, d))
    amt, revised, card, new_card = (n * 10000 for n in (a, b, c, d))
    g, game = pick(GAMES)
    w = pick(WORK)
    usage, canonical = pick([(g, game), (w, w)])
    uses = [canonical]
    p, q = rng.sample(PARTS, 2)
    pref, pref_key = pick(PREF)
    brand, other = rng.sample(["AMD", "인텔"], 2)
    one, two = pick(PAIRS)
    if rng.choice([True, False]):
        one, two = two, one
    h = say("FHD", "QHD", "4K")
    hz, fps = rng.sample([60, 75, 90, 100, 120, 144, 165, 180, 240], 2)
    screen = say("모니터", "화면", "디스플레이")
    pc = say("PC", "컴퓨터", "데스크톱", "데스크탑", "데탑")
    gpu = say("그래픽카드", "GPU", "글카", "그래픽 카드")
    cap = say("전부 합쳐", "총액은", "전체 상한은", "제 예산은", "다 합해서")
    yes = say(
        "적어 두겠습니다.",
        "확인했어요.",
        "더 바꿀 조건이 있을까요?",
        "말씀하신 조건으로 볼게요.",
    )
    budget = say(
        f"{cap} {x}입니다.",
        f"최대 {x} 선 생각하고 있어요.",
        f"{pc} 비용은 다 해서 {x}이에요.",
    )
    purpose = say(
        f"{usage} 위주예요.", f"주 용도는 {usage}입니다.", f"{usage} 할 때 쓸 겁니다."
    )
    candidates = say(
        f"{one} 다음은 {two}입니다.",
        f"A는 {one}, B는 {two}입니다.",
        f"왼쪽부터 {one}, {two} 순입니다.",
    )
    monitor = say(
        f"제 {screen} 정보는 {h} {hz}Hz예요.",
        f"{screen} 해상도가 {h}이고 주사율은 {hz}입니다.",
    )

    # No workload was specified, even when a suggestion or an old constraint is present.
    no = "no-use"
    yield sample(
        no,
        "change",
        budget,
        yes,
        say(
            f"상한 다시요. {y}까지입니다.",
            f"총액 {y}으로 정정하죠.",
            f"생각 바꿨어요. 최종 한도는 {y}.",
        ),
        budget_krw=revised,
    )
    yield sample(
        no,
        "change",
        f"{p} 재활용하고 {budget}",
        yes,
        f"{p} 대신 {q} 하나만 다시 쓰는 걸로 변경요.",
        keep=[q],
        budget_krw=amt,
    )
    yield sample(
        no,
        "change",
        f"제 {screen} 정보는 {h}이고 {fps}fps 목표예요.",
        yes,
        f"{screen} 주사율 조건만 추가해요. {hz}Hz.",
        resolution=h,
        hz=hz,
        fps=fps,
    )
    new_res = pick([v for v in ("FHD", "QHD", "4K") if v != h])
    yield sample(
        no,
        "change",
        monitor,
        yes,
        f"제가 잘못 봤어요. {new_res}입니다. {hz}헤르츠는 맞고요.",
        resolution=new_res,
        hz=hz,
    )
    yield sample(
        no,
        "change",
        f"{screen} 구입비도 들어가요. {budget}",
        yes,
        f"{screen} 따로 살게요. 지금 금액은 {pc} 본체에만 잡아주세요.",
        budget_krw=amt,
        scope="tower",
    )
    yield sample(
        no,
        "change",
        f"{pc} 본체만 살게요. {budget}",
        yes,
        f"{screen}도 원래 한도 안에서 같이 사는 걸로 정정할게요.",
        budget_krw=amt,
        scope="with_monitor",
    )
    yield sample(
        no,
        "change",
        f"{cap} {x}, {gpu} 쪽은 {u}만큼이에요.",
        yes,
        f"다른 액수는 두고 {gpu} 쪽만 {d}만 원으로요.",
        budget_krw=amt,
        gpu_krw=new_card,
    )
    yield sample(
        no,
        "change",
        f"{pc} 구성은 일단 {brand} 선호로 적고요. {pref}",
        yes,
        f"{brand} 선호 철회요. 대신 {other} 쪽으로 부탁합니다.",
        prefer=[pref_key, other],
    )
    yield sample(
        no,
        "recall",
        budget,
        f"한도를 {y}으로 조정할까요?",
        say(
            "그건 거절입니다. 제가 요청한 돈이 얼마죠?",
            "제안은 빼고 처음 말한 한도 확인이요.",
            "아직 조정 안 했습니다. 원래 총액은요?",
        ),
        budget_krw=amt,
    )
    yield sample(
        no,
        "recall",
        f"{p} 유지하고 {q}도 다시 씁니다.",
        yes,
        say(
            "다시 쓴다고 했던 거 둘이 뭐죠?",
            "새로 사지 않는 부품들을 다시 읊어 줄래요?",
            "챙겨올 기존 부품 목록을 확인할게요.",
        ),
        keep=[p, q],
    )
    yield sample(
        no,
        "recall",
        f"{pref}. {budget}",
        f"{game}용으로 맞출까요?",
        "게임 얘긴 한 적 없어요. 제 요청사항만 짚어보죠.",
        prefer=[pref_key],
        budget_krw=amt,
    )
    yield sample(
        no,
        "recall",
        f"{monitor} {fps}프레임 정도를 원해요.",
        yes,
        "제가 아까 요구했던 목표랑 모니터 정보 다시 확인이요.",
        resolution=h,
        hz=hz,
        fps=fps,
    )
    yield sample(
        no,
        "recall",
        f"{cap} {x}이고 {gpu}에는 {u}이 한도예요.",
        f"{gpu}에 {v}으로 바꾸시겠어요?",
        "반영하지 말고 확정한 두 금액만 재확인이요.",
        budget_krw=amt,
        gpu_krw=card,
    )
    yield sample(
        no,
        "accept",
        f"{pref}. {p} 부품은 재사용이요.",
        "추천 조합을 하나 정리했어요.",
        say(
            "그 안을 채택합니다.",
            "처음 제시한 조합 그대로 진행하죠.",
            "추천하신 구성 그대로 갈게요.",
        ),
        prefer=[pref_key],
        keep=[p],
    )
    yield sample(
        no,
        "accept",
        f"{budget} {screen}까지 살게요.",
        "나머지는 안내한 조합으로 하실래요?",
        "구성은 맡길 테니 추천하신 대로 해주세요.",
        scope="with_monitor",
        budget_krw=amt,
    )
    yield sample(
        no,
        "accept",
        f"{budget} {gpu} 배정액은 {u}.",
        "이 조건으로 한 구성을 뽑았어요.",
        "괜찮네요. 그 견적으로 정할래요.",
        budget_krw=amt,
        gpu_krw=card,
    )
    yield sample(
        no,
        "what_if",
        f"{budget} {p} 재사용이에요.",
        yes,
        f"가상으로 총액을 {y}까지 바꿔 보면요? 원래 걸 유지합니다.",
        keep=[p],
        budget_krw=amt,
        trial_budget_krw=revised,
    )
    yield sample(
        no,
        "what_if",
        f"{gpu}에 최대 {u}만 쓰려 해요. {pref}",
        yes,
        f"그럼 {gpu} 한도가 {v}인 경우도 예로 볼게요.",
        prefer=[pref_key],
        gpu_krw=card,
        trial_gpu_krw=new_card,
    )
    yield sample(
        no,
        "what_if",
        f"{cap} {x}이고 {gpu}에는 {u}을 잡아요.",
        yes,
        f"{gpu} 예산이 {v}이라면 잔액은요? 아직 결정하지 마세요.",
        budget_krw=amt,
        gpu_krw=card,
        trial_gpu_krw=new_card,
    )
    yield sample(
        no,
        "unclear",
        f"{p} 모델 둘을 추천해주세요. {budget}",
        "제품 A와 제품 B를 추천드렸어요.",
        say("그 제품으로 골라 둘게요.", "네, 그 모델로 바꾸죠.", "그쪽 걸로 하려고요."),
        budget_krw=amt,
        ask="reference",
    )
    yield sample(
        no,
        "unclear",
        f"{gpu} 두 개 비교하고 싶어요. {monitor}",
        candidates,
        "저걸 골라 달라는 뜻입니다.",
        resolution=h,
        hz=hz,
        ask="reference",
    )

    ask = "ask"
    yield sample(
        ask,
        "build",
        f"{pc} 새로 맞추려고요. {pref}",
        "주로 어떤 작업을 하시죠?",
        purpose,
        prefer=[pref_key],
        uses=uses,
        ask="budget",
    )
    yield sample(
        ask,
        "build",
        f"{screen} 값은 빼고 {pc} 한 대 견적 내주세요. {purpose}",
        uses=uses,
        scope="tower",
        ask="budget",
    )
    yield sample(
        ask,
        "build",
        f"새 {pc} 한 대 조립할 거예요. {budget}",
        "추가로 정한 조건은요?",
        f"{pref}. 아직 하는 일은 말씀 안 드렸어요.",
        budget_krw=amt,
        prefer=[pref_key],
        ask="usage",
    )
    yield sample(
        ask,
        "build",
        f"{budget} {screen}부터 본체까지 한 번에 새로 사요.",
        budget_krw=amt,
        scope="with_monitor",
        ask="usage",
    )
    yield sample(
        ask,
        "build",
        f"{budget} {usage} 할 {pc} 한 대 조립 부탁해요.",
        "화면도 예산에 포함되나요?",
        say(
            "그 부분을 아직 생각 중입니다.",
            "그걸 사야 할지 애매하네요.",
            "화면 포함 여부는 미정이에요.",
        ),
        budget_krw=amt,
        uses=uses,
        ask="scope",
    )
    yield sample(
        ask,
        "build",
        f"{usage}용 {pc} 장만할 생각입니다. {screen}까지 넣을지 말지가 고민이에요. {budget}",
        budget_krw=amt,
        uses=uses,
        ask="scope",
    )
    yield sample(
        ask,
        "recommend",
        f"{purpose} {pref}. 뭘 사는 게 나을지 추천해 줘요.",
        uses=uses,
        prefer=[pref_key],
        ask="target",
    )
    yield sample(
        ask,
        "recommend",
        f"{usage}에 쓸 부품을 하나 골라주세요. {budget}",
        uses=uses,
        budget_krw=amt,
        ask="target",
    )
    yield sample(
        ask,
        "recommend",
        f"{usage}용 {gpu} 제품 좀 추천해주세요. {monitor}",
        uses=uses,
        items=["그래픽카드"],
        resolution=h,
        hz=hz,
        ask="budget",
    )
    yield sample(
        ask,
        "upgrade",
        f"{budget} 업그레이드할 때 {p} 하나만 교체합니다.",
        items=[p],
        budget_krw=amt,
        ask="usage",
    )
    yield sample(
        ask,
        "upgrade",
        f"{q} 빼고 전부 교체할래요. {budget} {q} 하나는 계속 쓸 거예요.",
        keep=[q],
        budget_krw=amt,
        ask="usage",
    )
    yield sample(
        ask,
        "upgrade",
        f"{usage} 때문에 {p} 부품을 상위 제품으로 교체하고 싶어요. {q} 재사용합니다.",
        uses=uses,
        items=[p],
        keep=[q],
        ask="budget",
    )
    yield sample(
        ask,
        "change",
        f"{g}용 {pc} 견적을 얘기했어요. {budget}",
        yes,
        f"이전 용도는 취소하고 {w} 하나만 반영해 주세요.",
        budget_krw=amt,
        uses=[w],
    )
    yield sample(
        ask,
        "build",
        f"{budget} 새 {pc} 조립하려 합니다.",
        "용도를 아직 안 적어주셨어요.",
        purpose,
        budget_krw=amt,
        uses=uses,
    )
    yield sample(
        ask,
        "unclear",
        f"{usage}용으로 {gpu} 후보 두 장이요.",
        candidates,
        say(
            "그 카드를 원한다는 말이에요.",
            "그 제품으로 최종 결정할래요.",
            "그걸로 해 주시겠어요?",
        ),
        uses=uses,
        ask="reference",
    )

    # Change a single bucket, compare a hypothetical, then accept or reject it.
    alloc = "allocation"
    funds = {"budget_krw": amt, "gpu_krw": card}
    changed = {"budget_krw": amt, "gpu_krw": new_card}
    start = say(
        f"{cap} {x}이고 {gpu} 배정은 {u}입니다.",
        f"총 {a} 중 {gpu} {c} 생각해요. 만원 단위예요.",
        f"{gpu}에는 {u}, 모두 합쳐 {x}으로 해주세요.",
    )
    trial = say(
        f"{gpu}에 {v} 쓴다고 가정하면요?",
        f"그중 {gpu}에 {d}만원 넣으면 어떻게 돼요?",
        f"만약 {gpu} 한도만 {v}이라고 치면요?",
    )
    confirm = say(
        "그 금액으로 정할까요?",
        "가정한 금액을 반영할까요?",
        "방금 비교한 대로 변경할까요?",
    )
    yield sample(alloc, "what_if", start, yes, trial, **funds, trial_gpu_krw=new_card)
    yield sample(
        alloc,
        "change",
        start,
        yes,
        trial,
        confirm,
        say(
            "맞아요. 카드에만 방금 금액을 적용할게요.",
            "지금 말한 금액으로 글카만 확정입니다.",
            "그러죠. GPU 배분을 그렇게 바꾸고 총액은 그대로요.",
        ),
        **changed,
    )
    yield sample(
        alloc,
        "change",
        start,
        f"{gpu} 배분 얘기를 이어갈까요?",
        f"{d}만이면 어떨까요?",
        confirm,
        f"{gpu} 얘기 맞아요. 그걸로 확정하죠.",
        **changed,
    )
    yield sample(
        alloc,
        "what_if",
        start,
        yes,
        trial,
        confirm,
        "아직 수정 없이 두 경우만 비교해주세요.",
        **funds,
        trial_gpu_krw=new_card,
    )
    yield sample(
        alloc,
        "recall",
        start,
        yes,
        trial,
        confirm,
        "아까 가정은 버려요. 원래 카드 한도 얼마였죠?",
        **funds,
    )
    yield sample(
        alloc,
        "change",
        start,
        f"예산을 {y}으로 바꿔볼까요?",
        f"전체는 됐고 {gpu} 몫만 {v}까지요.",
        **changed,
    )
    yield sample(
        alloc,
        "change",
        start,
        yes,
        f"{gpu} 비용은 고정하고 전체는 {b}까지로 변경요. 만 원 단위로.",
        budget_krw=revised,
        gpu_krw=card,
    )
    yield sample(
        alloc,
        "what_if",
        f"{purpose} {start}",
        yes,
        f"만약 합계 {y}에 {gpu} {v}이라면 얼마 남는지 볼래요.",
        **funds,
        trial_gpu_krw=new_card,
        trial_budget_krw=revised,
        uses=uses,
    )
    yield sample(
        alloc,
        "change",
        f"{purpose} {start}",
        yes,
        trial,
        confirm,
        f"다시 생각하니 총 {y}에 {gpu} {v} 둘 다 확정할게요.",
        budget_krw=revised,
        gpu_krw=new_card,
        uses=uses,
    )
    yield sample(
        alloc,
        "what_if",
        f"{start} {pref}",
        yes,
        f"합계만 {y}이 되면 어떨지 궁금합니다. 바꾸지는 말고요.",
        **funds,
        trial_budget_krw=revised,
        prefer=[pref_key],
    )
    yield sample(
        alloc,
        "recall",
        f"{start} {purpose}",
        f"전체 {y}, {gpu}에는 {v}으로 설정할까요?",
        "둘 다 거절요. 확정금액 두 가지가 어떻게 되죠?",
        **funds,
        uses=uses,
    )
    yield sample(
        alloc,
        "change",
        f"{start} {p} 재사용입니다.",
        yes,
        f"{gpu} 예산 {v} 말고 기존 금액을 두고 합계만 {y}으로 바꾸죠.",
        budget_krw=revised,
        gpu_krw=card,
        keep=[p],
    )
    yield sample(
        alloc,
        "change",
        f"{purpose} {budget}",
        f"{gpu}에 {u}을 쓸까요?",
        f"그 금액은 말고 {d}만, {gpu}에만요.",
        **changed,
        uses=uses,
    )
    yield sample(
        alloc,
        "change",
        f"{gpu} 한도는 {u}으로 할게요. {pref}",
        f"총액은 {x} 어떠세요?",
        f"총액은 결정 안 합니다. {gpu}만 {v}으로 정정할게요.",
        gpu_krw=new_card,
        prefer=[pref_key],
    )

    # Korean numerals, mixed script and context-dependent short replies.
    cash = "money"
    word, other_word, small = (hangul(n) for n in (a, b, c))
    mixed = say(
        f"{a // 100}백{a % 100}만 원" if a % 100 else f"{a // 100}백만 원",
        f"{a * 10000:,} 원",
        f"{a} 만원",
    )
    yield sample(
        cash,
        "build",
        f"{word}만 원 안에서 {usage} 할 {pc} 새로 조립해 줘요.",
        budget_krw=amt,
        uses=uses,
    )
    yield sample(
        cash,
        "build",
        f"{purpose} 조립 견적에 {screen}도 넣고 전부 {word}만원입니다.",
        budget_krw=amt,
        uses=uses,
        scope="with_monitor",
    )
    yield sample(
        cash,
        "build",
        f"{pc} 본체만 {mixed} 한도입니다. {purpose}",
        budget_krw=amt,
        uses=uses,
        scope="tower",
    )
    yield sample(
        cash,
        "build",
        f"조립컴 하나 보려고요. {pref}",
        "한도하고 용도를 알려주세요.",
        f"총 {word}만이요. {purpose}",
        budget_krw=amt,
        uses=uses,
        prefer=[pref_key],
    )
    yield sample(
        cash,
        "upgrade",
        f"{p} 교체 비용 다 합쳐 {small}만 원입니다. {purpose}",
        budget_krw=card,
        uses=uses,
        items=[p],
    )
    yield sample(
        cash,
        "recommend",
        f"{usage}에 쓸 {gpu} 골라줘요.",
        "그래픽카드에만 쓸 금액이 있나요?",
        f"{small}만원까진 내겠습니다.",
        items=["그래픽카드"],
        uses=uses,
        gpu_krw=card,
    )
    yield sample(
        cash,
        "change",
        f"제 한도는 {word}만 원이고 {pref}",
        yes,
        f"다시 계산해 보니 {other_word}만원으로 바로잡을게요.",
        budget_krw=revised,
        prefer=[pref_key],
    )
    yield sample(
        cash,
        "change",
        f"{purpose} {cap} {mixed} 가능합니다.",
        "총액을 몇 만 원으로 바꿀까요?",
        f"{b}입니다. 이걸로 확정해주세요.",
        budget_krw=revised,
        uses=uses,
    )
    yield sample(
        cash,
        "recall",
        f"{screen} 포함해서 총 {word}만원이라고 했어요.",
        f"{y}도 가능할까요?",
        "그건 아니고 제가 잡아둔 금액을 확인하려고요.",
        budget_krw=amt,
        scope="with_monitor",
    )
    yield sample(
        cash,
        "what_if",
        f"{word}만 원으로 {pc} 사려고 해요. {purpose}",
        yes,
        f"비교만 할게요. {other_word}만 원일 때는요?",
        budget_krw=amt,
        trial_budget_krw=revised,
        uses=uses,
    )
    yield sample(
        cash,
        "build",
        f"{w}용 {pc} 조립 부탁해요. {word}만 원 말고 {b * 10000:,}원이 최종 예산입니다.",
        budget_krw=revised,
        uses=[w],
    )
    yield sample(
        cash,
        "build",
        f"{usage}에 쓸 {pc} 조립하는데 {cap} {word}만 원, {gpu} {small}만 원입니다.",
        **funds,
        uses=uses,
    )
    yield sample(
        cash,
        "change",
        f"총 {a}에 {gpu} {c}입니다. 단위는 전부 만원.",
        yes,
        f"나머지는 그대로예요. {gpu}만 {d}까지로 바꿔 주세요.",
        **changed,
    )

    ref = "reference"
    pair_start = say(
        f"{gpu} 두 모델 추천을 원해요.",
        f"{gpu} 후보 두 개 볼 수 있나요?",
        f"두 가지 {gpu} 제품을 제안받고 싶어요.",
    )
    left = say("첫 번째", "맨 앞", "왼쪽", "1번")
    right = say("두 번째", "뒤쪽", "오른쪽", "2번")
    yield sample(
        ref,
        "unclear",
        f"{pair_start} {budget}",
        candidates,
        say(
            "이 카드가 마음에 드니 이걸로요.",
            "그 모델로 진행하면 됩니다.",
            "그거 선택했는데요.",
            "그 카드를 넣기로 하죠.",
        ),
        budget_krw=amt,
        ask="reference",
    )
    yield sample(
        ref,
        "unclear",
        f"{pair_start} {gpu} 한도는 {u}입니다.",
        candidates,
        "그걸로 교체한다고 해주세요.",
        gpu_krw=card,
        ask="reference",
    )
    yield sample(
        ref,
        "unclear",
        f"{purpose} {pair_start}",
        candidates,
        "그 제품으로 선택해 볼게요.",
        uses=uses,
        ask="reference",
    )
    yield sample(
        ref,
        "unclear",
        f"{pair_start} {pref}",
        candidates,
        "그중 그 모델 가격을 알고 싶어요.",
        prefer=[pref_key],
        ask="reference",
    )
    yield sample(
        ref,
        "change",
        f"{pair_start} {budget}",
        candidates,
        f"{right} 모델을 넣는 걸로 변경하겠습니다.",
        budget_krw=amt,
        items=[two],
    )
    yield sample(
        ref,
        "change",
        f"{purpose} {pair_start}",
        candidates,
        f"{right} 말고 {left} 후보로 바꿔주세요.",
        uses=uses,
        items=[one],
    )
    yield sample(
        ref,
        "price",
        f"{gpu} 두 개 추천 받고 싶어요. {purpose}",
        candidates,
        f"{left} 후보의 가격만 먼저 알아봐줘요.",
        uses=uses,
        items=[one],
    )
    yield sample(
        ref,
        "stock",
        f"{pair_start} {budget}",
        candidates,
        f"{right} 카드는 수량이 아직 있나요?",
        budget_krw=amt,
        items=[two],
    )
    yield sample(
        ref,
        "compare",
        f"{purpose} {pair_start}",
        candidates,
        f"선택 전에 {left} 제품과 {right} 제품 차이를 설명해주세요.",
        uses=uses,
        items=[one, two],
    )
    yield sample(
        ref,
        "spec",
        f"{pair_start} {monitor}",
        candidates,
        f"{right} 제품 메모리 용량이 몇 기가인가요?",
        resolution=h,
        hz=hz,
        items=[two],
    )
    yield sample(
        ref,
        "accept",
        f"{budget} {purpose} 견적은 하나만 내주세요.",
        "하나의 조합을 제안했습니다.",
        "방금 제시한 조합을 그대로 선택할게요.",
        budget_krw=amt,
        uses=uses,
    )
    yield sample(
        ref,
        "accept",
        f"{p} 남기고 {pref} 조합을 하나만 추천해줘요.",
        "한 가지 구성을 보내드렸어요.",
        "네 그 안으로 할게요.",
        keep=[p],
        prefer=[pref_key],
    )

    choice = "preference"
    yield sample(
        choice,
        "accept",
        f"{pref}. {budget}",
        "추천받은 안으로 갈까요?",
        say(
            "그 견적을 선택합니다.",
            "네 남은 부분은 추천해 주신 대로요.",
            "좋습니다. 제시하신 구성으로 결정했어요.",
        ),
        prefer=[pref_key],
        budget_krw=amt,
    )
    yield sample(
        choice,
        "accept",
        f"{p} 유지하고 {purpose} {pref}",
        "한 조합으로 묶어 드렸어요.",
        "정리하신 대로 정할게요.",
        keep=[p],
        prefer=[pref_key],
        uses=uses,
    )
    yield sample(
        choice,
        "accept",
        f"{p} 다시 쓰고 {brand} 제외요. {budget}",
        "조건에 맞춰 안을 드렸어요.",
        "그대로 해 주시면 됩니다.",
        keep=[p],
        exclude=[brand],
        budget_krw=amt,
    )
    yield sample(
        choice,
        "accept",
        f"{brand} 쪽 선호합니다. {pref}. {purpose}",
        "이 안으로 진행해도 될까요?",
        "보여주신 구성 좋습니다.",
        prefer=[brand, pref_key],
        uses=uses,
    )
    yield sample(
        choice,
        "change",
        f"{brand} CPU를 선호해요. {budget}",
        yes,
        f"지금은 {other} 선호로 수정할게요. 앞 브랜드에 제한은 없어요.",
        budget_krw=amt,
        prefer=[other],
    )
    yield sample(
        choice,
        "change",
        f"{brand} 제품 제외하고 {pref}. {budget}",
        yes,
        "제외 조건만 철회합니다. 나머지는 같이 가요.",
        budget_krw=amt,
        prefer=[pref_key],
    )
    yield sample(
        choice,
        "change",
        f"{pref}. 지금 {p} 부품은 다시 쓸 생각입니다.",
        yes,
        f"기존 부품은 {q}만 쓰겠습니다. 나머지 조건은 유지할게요.",
        prefer=[pref_key],
        keep=[q],
    )
    yield sample(
        choice,
        "change",
        f"{p} 하나만 계속 쓰려고요. {purpose}",
        yes,
        f"보니 {q}도 문제없네요. 두 개 다 재사용으로 수정요.",
        uses=uses,
        keep=[p, q],
    )
    yield sample(
        choice,
        "change",
        f"{purpose} {brand} 제품이 좋아요. {budget}",
        yes,
        f"이제 {brand} 제외에 {other} 우선 조건으로 수정해요.",
        exclude=[brand],
        prefer=[other],
        uses=uses,
        budget_krw=amt,
    )
    yield sample(
        choice,
        "change",
        f"{purpose} {budget}",
        f"{brand} CPU를 선호하시나요?",
        f"특별한 선호 없어요. 대신 {other}만 빼 주세요.",
        budget_krw=amt,
        uses=uses,
        exclude=[other],
    )
    yield sample(
        choice,
        "recall",
        f"{p} 살리고 {brand}만 피할게요. {pref}",
        yes,
        "정해둔 재사용하고 선호랑 제외 조건을 알려주세요.",
        keep=[p],
        prefer=[pref_key],
        exclude=[brand],
    )
    yield sample(
        choice,
        "change",
        f"{pref}. {p} 쓰던 걸 다시 쓸게요. {purpose}",
        yes,
        f"방금 말한 취향은 잊고 {p}만 계속 사용할게요. 용도는 그대로.",
        uses=uses,
        keep=[p],
    )
    yield sample(
        choice,
        "accept",
        f"소음이 적은 쪽으로요. {p} 그대로 쓸게요. {budget}",
        "견적 한 개 제안드렸습니다.",
        "그 조합이 딱 좋습니다. 진행해요.",
        prefer=["저소음"],
        keep=[p],
        budget_krw=amt,
    )

    disp = "display"
    yield sample(
        disp,
        "build",
        f"{g} 할 {pc} 하나 맞춥니다. {budget} 지금 {screen} 정보는 {h} {hz}짜리, 게임 목표는 {fps}fps.",
        budget_krw=amt,
        uses=[game],
        resolution=h,
        hz=hz,
        fps=fps,
    )
    yield sample(
        disp,
        "build",
        f"{budget} 새 {pc} 한 대 맞춰서 {g} 하고 싶어요.",
        "주사율과 해상도 부탁드립니다.",
        f"{h} {hz} 쓰고 있어요. {fps}프레임 이상이면 돼요.",
        budget_krw=amt,
        uses=[game],
        resolution=h,
        hz=hz,
        fps=fps,
    )
    yield sample(
        disp,
        "build",
        f"{g}용 {pc} 조립하는데 {h} {fps}프레임을 원해요. {budget} 주사율은 확인 전입니다.",
        budget_krw=amt,
        uses=[game],
        resolution=h,
        fps=fps,
    )
    yield sample(
        disp,
        "build",
        f"{pc} 조립할게요. {purpose} {budget}",
        "모니터 주사율은 어느 정도인가요?",
        f"해상도는 {h}이고 주사율은 {hz}입니다.",
        budget_krw=amt,
        uses=uses,
        resolution=h,
        hz=hz,
    )
    yield sample(
        disp,
        "build",
        f"{screen} 이미 주문해서 {pc}만 구입해요. {budget} {purpose}",
        budget_krw=amt,
        uses=uses,
        scope="tower",
    )
    yield sample(
        disp,
        "build",
        f"{budget} {usage} 전용 새 {pc} 부탁합니다.",
        "화면 비용은 어떻게 잡을까요?",
        f"집에 {screen} 있으니 본체만 계산해 주세요.",
        budget_krw=amt,
        uses=uses,
        scope="tower",
    )
    yield sample(
        disp,
        "build",
        f"{usage}용으로 {pc} 한 대 조립 계획이에요. {budget} {screen}도 이 금액에 맞춰 주세요.",
        budget_krw=amt,
        uses=uses,
        scope="with_monitor",
    )
    yield sample(
        disp,
        "change",
        f"{monitor} {g}에서 {fps}fps는 내고 싶어요.",
        yes,
        f"아 게임 목표만 {fps + 10}프레임으로 바꿔요. 화면은 그대로요.",
        uses=[game],
        resolution=h,
        hz=hz,
        fps=fps + 10,
    )
    yield sample(
        disp,
        "change",
        f"{screen} 해상도가 {h}이고 주사율은 {hz}입니다. {purpose}",
        yes,
        f"주사율 오타났어요. 정확히 {hz + 5}예요.",
        uses=uses,
        resolution=h,
        hz=hz + 5,
    )
    yield sample(
        disp,
        "change",
        f"조립할 때 {screen}도 사려 했어요. {purpose} {budget}",
        yes,
        f"{screen} 장만해서 견적에서 빼 주세요. 본체만요.",
        budget_krw=amt,
        scope="tower",
        uses=uses,
    )

    part = "component"
    yield sample(
        part,
        "upgrade",
        f"전체 지출은 {u}이고 {p} 부품만 바꿀래요.",
        budget_krw=card,
        items=[p],
        ask="usage",
    )
    yield sample(
        part,
        "upgrade",
        f"구형 {pc}에서 {p}만 교체할래요. {budget}",
        "주로 어떻게 사용하시나요?",
        purpose,
        budget_krw=amt,
        items=[p],
        uses=uses,
    )
    yield sample(
        part,
        "upgrade",
        f"{p} 업그레이드하고 기존 {q} 재활용할 겁니다. 비용은 전부 {u}.",
        budget_krw=card,
        items=[p],
        keep=[q],
        ask="usage",
    )
    yield sample(
        part,
        "upgrade",
        f"쓰던 {pc}에서 {p} 교체를 원해요. {purpose} {pref}",
        items=[p],
        uses=uses,
        prefer=[pref_key],
        ask="budget",
    )
    yield sample(
        part,
        "recommend",
        f"{usage}용으로 부품을 추천받고 싶어요. {budget}",
        "찾는 부품을 알려주세요.",
        f"{p} 하나가 필요합니다.",
        budget_krw=amt,
        uses=uses,
        items=[p],
    )
    yield sample(
        part,
        "upgrade",
        f"램만 새걸로 갈고 싶습니다. {budget} {purpose}",
        budget_krw=amt,
        uses=uses,
        items=["메모리"],
    )
    yield sample(
        part,
        "change",
        f"{g} 위주였고 {p} 유지에 {budget}",
        yes,
        f"이제 그 게임은 접고 {w}에만 써요. 부품이랑 돈은 그대로입니다.",
        budget_krw=amt,
        keep=[p],
        uses=[w],
    )
    yield sample(
        part,
        "change",
        f"{purpose} {pref}. {budget}",
        yes,
        "용도 미정으로 돌려주세요. 취향과 한도는 유지요.",
        budget_krw=amt,
        prefer=[pref_key],
    )
    yield sample(
        part,
        "support",
        f"{pc} 쓰는 중에 {p} 쪽 문제가 있어요.",
        "부품을 새로 구매하실 건가요?",
        f"{p} 고장으로 수리 접수할래요. 교체 견적 아니에요.",
        items=[p],
    )
    yield sample(
        part,
        "compare",
        f"{g} 하려고 하는데 {one} 대 {two} 차이가 궁금해요. {h}에서 씁니다.",
        uses=[game],
        items=[one, two],
        resolution=h,
    )
    yield sample(
        part,
        "price",
        f"{gpu}에 {u} 넣을 계획입니다. {purpose} 그런데 {one} 시세가 얼마쯤인가요?",
        uses=uses,
        gpu_krw=card,
        items=[one],
    )
