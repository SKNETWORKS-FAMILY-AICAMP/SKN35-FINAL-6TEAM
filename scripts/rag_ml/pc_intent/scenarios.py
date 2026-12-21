"""Fictional requests for supervised state extraction. No seller facts or answers."""

import random
import re

# Alternate informal mentions with the search terms used for evaluation.
GAMES = [
    ("배그", "배틀그라운드"),
    ("롤", "리그 오브 레전드"),
    ("옵치2", "오버워치 2"),
    ("로아", "로스트아크"),
    ("발로", "발로란트"),
    ("오버워치 2", "오버워치 2"),
    ("배틀그라운드", "배틀그라운드"),
    ("메이플", "메이플스토리"),
    ("마크", "마인크래프트"),
    ("리그 오브 레전드", "리그 오브 레전드"),
    ("발로란트", "발로란트"),
    ("로스트아크", "로스트아크"),
]
WORK = [
    "영상 편집",
    "사진 보정",
    "프리미어 프로",
    "블렌더",
    "포토샵",
    "다빈치 리졸브",
    "문서 작업",
    "코딩",
    "3D 모델링",
    "게임 방송",
    "오토캐드",
    "애프터 이펙트",
]
PARTS = ["그래픽카드", "CPU", "SSD", "메인보드", "케이스", "파워", "CPU 쿨러", "메모리", "모니터"]
PAIRS = [
    ("RTX 4060", "RTX 4070"),
    ("RX 7600", "RTX 4060"),
    ("RTX 4070 SUPER", "RX 7800 XT"),
    ("RTX 3060", "RTX 4060 Ti"),
    ("RX 6600", "RX 7600"),
    ("RTX 4060 Ti", "RTX 4070"),
    ("RTX 3070", "RTX 3080"),
    ("RX 6700 XT", "RTX 3060 Ti"),
    ("RTX 4070", "RX 7700 XT"),
    ("RTX 3060 Ti", "RTX 4060"),
    ("RTX 4070 Ti", "RTX 4080"),
    ("RX 7900 XT", "RTX 4070 Ti"),
]
CPU = [
    "Ryzen 5 5600",
    "Ryzen 5 7600",
    "i5-12400F",
    "i7-13700K",
    "Ryzen 7 7700",
    "i5-14400F",
    "Ryzen 7 5800X",
    "i5-13600K",
]
BOARD = ["B550", "B650", "B760", "Z790", "X570", "A620", "H610", "Z690"]
PREF = [
    ("팬 소리 좀 덜 나는 걸로", "저소음"),
    ("소음이 작았으면 좋겠음", "저소음"),
    ("화이트로 통일하고 싶어요", "화이트"),
    ("흰색으로 맞춰줘", "화이트"),
    ("검은색 계열이 좋아요", "블랙"),
    ("최대한 아담하게", "소형"),
    ("조명은 안 나오는 쪽으로", "무조명"),
    ("책상 위라 작은 게 좋아요", "소형"),
    ("전기 적게 먹는 쪽을 선호해요", "저전력"),
    ("블랙으로 부탁", "블랙"),
]
ORDER = [
    "intent",
    "budget_krw",
    "gpu_krw",
    "trial_budget_krw",
    "trial_gpu_krw",
    "scope",
    "uses",
    "resolution",
    "hz",
    "fps",
    "keep",
    "exclude",
    "prefer",
    "items",
    "ask",
]


def example(source, group, turns, intent, **fields):
    data = {"intent": intent, **fields}
    if data.keys() - set(ORDER):
        raise ValueError("unknown target field")
    return {
        "source": source,
        "group": group,
        "task": "plan",
        "turns": turns if isinstance(turns, list) else [turns],
        "target": {k: data[k] for k in ORDER if k in data},
    }


def plans():
    rng = random.Random(102544)
    seen = set()
    for epoch in range(18):

        def add(turns, intent, **fields):
            row = example("synthetic", f"pc-{len(seen):04}", turns, intent, **fields)
            # Same customer input with cosmetic spelling changes adds little supervision.
            signature = re.sub(r"\W", "", " ".join(row["turns"][::2]).casefold())
            if signature not in seen:
                seen.add(signature)
                yield "train", row

        def money(n):
            return rng.choice([f"{n}만 원", f"{n}만원", f"{n * 10000:,}원", f"{n}만"])

        g, game = GAMES[epoch % len(GAMES)]
        w = WORK[(epoch * 5 + 2) % len(WORK)]
        h, res = rng.choice(
            [("풀HD", "FHD"), ("큐에이치디", "QHD"), ("QHD", "QHD"), ("FHD", "FHD"), ("4K", "4K")]
        )
        hz = rng.choice([60, 75, 120, 144, 165, 180, 240])
        fps = rng.choice([60, 90, 100, 120, 144])
        a, b = rng.sample(range(90, 271, 5), 2)
        ga, gb = rng.sample(range(30, 81, 5), 2)
        x, y, u, v = map(money, [a, b, ga, gb])
        a, b, ga, gb = (n * 10000 for n in [a, b, ga, gb])
        p, q = rng.sample(PARTS, 2)
        pref, pref_key = PREF[epoch % len(PREF)]
        one, two = PAIRS[epoch % len(PAIRS)]
        if epoch >= len(PAIRS):
            one, two = two, one
        cpu, board = rng.choice(CPU), rng.choice(BOARD)
        brand, other = rng.choice([("AMD", "인텔"), ("인텔", "AMD")])
        common = {"budget_krw": a, "uses": [game]}
        work = {"budget_krw": a, "uses": [w]}
        tower = dict(**common, scope="tower")
        monitor = {"resolution": res, "hz": hz}
        initial = [
            f"{g} 할 새 컴퓨터, 본체만 {x} 이내로 부탁해요.",
            f"화면 빼고 {x}. 주로 {g} 합니다. 조립 PC 견적 부탁해요.",
            f"신규로 본체만 맞출게요! {g}용이고 총 {x}",
            f"{x} 갖고 {g} 돌릴 데탑 본체만 사고 싶음",
            f"{g} 하려고 하는데 모니터 제외 {x}로 PC 조립 가능할까요?",
            f"한도는 {x}입니다. 본체만 새로 구해요. 게임은 {g}만 해요.",
        ][epoch % 6]
        frame = f"쓰는 모니터가 {h} {hz}Hz입니다."
        confirm = [
            "조건 확인했습니다. 더 원하는 게 있나요?",
            "네.",
            "추가 요청 있으세요?",
            "알겠습니다.",
        ][epoch % 4]
        # New quotes, mixed workloads, purchase scope and missing information.
        yield from add(initial, "build", **tower)
        yield from add(f"{x} 잡고 {g}용 조립컴 사려고요. {frame}", "build", **common, **monitor)
        yield from add(
            f"{frame} {g}에서 {fps}프레임 목표로 새로 견적 짜줘. 예산 {x}.",
            "build",
            **common,
            **monitor,
            fps=fps,
        )
        yield from add(
            f"{g} {h} {fps}fps 방어가 목표임 컴 맞춰주세요 {x}까지",
            "build",
            **common,
            resolution=res,
            fps=fps,
        )
        yield from add(
            f"{g} 주로 하고 {w}도 해요. 모니터까지 전부 {x}으로 새로 맞추고 싶어요",
            "build",
            **common | {"uses": [game, w], "scope": "with_monitor"},
        )
        yield from add(
            f"아이가 {g} 하려고 해요. 화면은 있고 본체 새로 살 건데 {x}. {pref}",
            "build",
            **tower,
            prefer=[pref_key],
        )
        yield from add(
            f"견적 좀요 {w}용 데스크탑 {x} 아래. 모니터는 금액에서 빼주세요",
            "build",
            **work,
            scope="tower",
        )
        yield from add(
            f"첫 조립입니다. {w}이 주목적이고 가끔 {g}도 합니다. {x} 생각하고 있어요",
            "build",
            budget_krw=a,
            uses=[w, game],
        )
        yield from add(
            f"조립pc {w}용 하나 사려구요 총 {x}, 글카에만 {u} 잡음", "build", **work, gpu_krw=ga
        )
        yield from add(
            f"{x} 예산으로 {w} 할 본체 새로 견적 내줘. {brand} CPU 말고",
            "build",
            **work,
            exclude=[brand],
        )
        yield from add(
            f"{g} 풀옵으로 즐기고 싶은데 컴 한 대 얼마 잡아야 할지 모르겠어요. 조립 견적 가능? {frame}",
            "build",
            uses=[game],
            **monitor,
            ask="budget",
        )
        yield from add(
            f"{w}용으로 새 본체 사려는데 {pref}", "build", uses=[w], ask="budget", prefer=[pref_key]
        )
        yield from add(
            f"새 컴 첨 사봐요. 모니터 포함 {x} 선에서 맞춰 주실 수 있나요?",
            "build",
            budget_krw=a,
            scope="with_monitor",
            ask="usage",
        )
        yield from add(
            f"조립식 본체 보고 있어요. {x}까지 쓸 수 있고 {pref}",
            "build",
            budget_krw=a,
            ask="usage",
            prefer=[pref_key],
        )
        yield from add(
            f"모니터 값까지 합친 건지 아직 못 정했는데 {x}로 {g} 새 견적 좀",
            "build",
            **common,
            ask="scope",
        )
        yield from add(
            f"제 {p} 바꾸려고요. {g} 때문에요. {x}까지 가능", "upgrade", **common, items=[p]
        )
        yield from add(
            f"지금 있는 {p}는 재사용. {w} 때문에 나머지 업글할 건데 한도 {x}",
            "upgrade",
            **work,
            keep=[p],
        )
        yield from add(
            f"새로 다 사긴 아깝고 {one} 그대로 쓰면서 {w}용으로 업그레이드 도와주세요",
            "upgrade",
            uses=[w],
            keep=[one],
            ask="budget",
        )
        yield from add(
            f"{cpu}는 놔두고 {g}용으로 그래픽만 교체하려고요. 글카 예산 {u}",
            "upgrade",
            uses=[game],
            keep=[cpu],
            items=["그래픽카드"],
            gpu_krw=ga,
        )
        yield from add(
            f"{g} 끊겨서 업글하려는데 {p}만 갈아도 될까요? {frame}",
            "upgrade",
            uses=[game],
            items=[p],
            **monitor,
            ask="budget",
        )
        yield from add(
            f"업그레이드할래요 {x} 안에서 {q} 빼고는 다 바꿀 수 있어요",
            "upgrade",
            budget_krw=a,
            keep=[q],
            ask="usage",
        )
        yield from add(
            f"{w}할 때 답답해서 {p}를 교체할까 합니다. {q}는 그대로, 쓸 돈은 {x}",
            "upgrade",
            **work,
            items=[p],
            keep=[q],
        )
        # Similar wording, different intent. Quotes are examples, never product facts.
        yield from add(
            f"{one}이랑 {two} 비교 좀. {g} {h} 기준으로",
            "compare",
            uses=[game],
            resolution=res,
            items=[one, two],
        )
        yield from add(
            f"{w} 하기에 {two}보다 {one} 쪽이 나아요? 차이만 알려줘",
            "compare",
            uses=[w],
            items=[two, one],
        )
        yield from add(
            f"{cpu}랑 {board} 보드 같이 써도 되나요", "compatibility", items=[cpu, board]
        )
        yield from add(
            f"{board}에 {cpu} 꽂히는지만 궁금합니다. 견적은 됐고요",
            "compatibility",
            items=[board, cpu],
        )
        yield from add(f"{one} 지금 매장 가격이 어떻게 돼요?", "price", items=[one])
        yield from add(f"{two} 살 수 있나요 재고 있어요?", "stock", items=[two])
        yield from add(f"{one} 메모리 용량 알려줘요", "spec", items=[one])
        yield from add(f"{cpu} 코어가 몇 갠가요?", "spec", items=[cpu])
        yield from add(f"{two} 화면이 안 떠요. 수리 어디서 맡겨요", "support", items=[two])
        yield from add(
            f"{g}용 {p} 추천받고 싶어요. 전체 예산이 {x}입니다", "recommend", **common, items=[p]
        )
        yield from add(
            f"{w}에 쓸 그래픽카드 좀 골라줘 {u}까지만 글카에 투자할게",
            "recommend",
            uses=[w],
            gpu_krw=ga,
            items=["그래픽카드"],
        )
        yield from add(f"{w} 할 건데 뭐 사는 게 좋아요?", "recommend", uses=[w], ask="target")
        yield from add(
            f"{h} {hz}Hz에서 {g} 하기 좋은 그래픽카드 추천 좀",
            "recommend",
            uses=[game],
            **monitor,
            items=["그래픽카드"],
            ask="budget",
        )
        # The customer, not the agent, owns the constraints.
        yield from add(
            [f"{g}용 새 본체 추천해주세요.", "전체 예산은요?", f"최대 {x}이요. {frame}"],
            "build",
            **common,
            **monitor,
        )
        yield from add(
            [
                f"조립 PC 맞출 건데 총 {x} 있어요.",
                "주로 어떤 용도인가요?",
                f"거의 {w}하고 {g}도 조금요",
            ],
            "build",
            budget_krw=a,
            uses=[w, game],
        )
        yield from add(
            [
                f"{w} 할 PC 신규 견적 부탁",
                "예산을 알려주세요.",
                f"{x}",
                "모니터도 포함인가요?",
                "네 모니터까지요",
            ],
            "build",
            **work,
            scope="with_monitor",
        )
        yield from add(
            [initial, "화면 해상도와 주사율은요?", f"{h}에 {hz}헤르츠요"],
            "build",
            **tower,
            **monitor,
        )
        yield from add(
            [
                initial,
                "화면 환경을 알려주세요.",
                frame,
                "원하시는 게임 프레임은요?",
                f"{fps} 정도만 유지되면 돼요",
            ],
            "build",
            **tower,
            **monitor,
            fps=fps,
        )
        yield from add(
            [initial, "화면 환경을 알려주세요.", frame, "목표 FPS도 있나요?", "그건 잘 모르겠어요"],
            "build",
            **tower,
            **monitor,
        )
        yield from add(
            [initial, confirm, f"정정할게요. 본체 예산을 {y}으로 변경해주세요"],
            "change",
            **tower | {"budget_krw": b},
        )
        yield from add(
            [initial, confirm, f"잠깐 {y}까지 쓸 수 있다고 치면 뭐가 달라져요?"],
            "what_if",
            **tower,
            trial_budget_krw=b,
        )
        yield from add(
            [initial, confirm, f"모니터도 같은 예산에 포함시켜줘. {h}로"],
            "change",
            **common,
            scope="with_monitor",
            resolution=res,
        )
        yield from add(
            [initial, confirm, f"{g} 안 해요. {w} 전용으로 다시요"], "change", **work, scope="tower"
        )
        yield from add(
            [initial, confirm, f"아 {w}도 하니까 같이 봐 줘요"],
            "change",
            **tower | {"uses": [game, w]},
        )
        yield from add(
            [initial, confirm, f"{pref}. 그리고 {brand} CPU 제외 부탁"],
            "change",
            **tower,
            prefer=[pref_key],
            exclude=[brand],
        )
        yield from add(
            [initial, f"예산을 {y}으로 올려 볼까요?", "아니요. 제가 처음 말한 예산 얼마였죠?"],
            "recall",
            **tower,
        )
        yield from add(
            [
                initial,
                confirm,
                f"{y}로 올린다면?",
                "가정으로 비교해 볼게요.",
                "실제로는 얼마라고 했죠?",
            ],
            "recall",
            **tower,
        )
        yield from add(
            [initial, confirm, f"{y}로 올린다면?", "비교용 금액입니다.", "그 금액으로 확정할게요"],
            "change",
            **tower | {"budget_krw": b},
        )
        yield from add([initial, "그래픽에 얼마 배정하시나요?", u], "change", **tower, gpu_krw=ga)
        yield from add(
            [initial, f"그래픽카드에 {u} 쓸까요?", f"아뇨 글카는 {v}로, 전체 한도는 그대로요"],
            "change",
            **tower,
            gpu_krw=gb,
        )
        yield from add(
            [initial, "현재 구성으로 안내드릴까요?", "응 그 조합으로 해줘"], "accept", **tower
        )
        anchor = f"{w} 조립 견적 총 {x}, 그래픽카드는 {u}로 정했어요."
        both = dict(**work, gpu_krw=ga)
        yield from add(
            [anchor, confirm, f"GPU {v}라고 가정했을 때 나머지 부품에 얼마 써요?"],
            "what_if",
            **both,
            trial_gpu_krw=gb,
        )
        yield from add(
            [anchor, confirm, f"GPU {v}로 바꿔요. 총액은 놔두고"],
            "change",
            **both | {"gpu_krw": gb},
        )
        yield from add(
            [anchor, confirm, f"총 예산만 {y}으로 확정요. 그래픽 쪽은 손대지 말고"],
            "change",
            **both | {"budget_krw": b},
        )
        yield from add(
            [anchor, confirm, f"글카 {v}로 바꾸지 말아 주세요. 제가 정한 건 얼마죠?"],
            "recall",
            **both,
        )
        yield from add(
            [anchor, confirm, f"그래픽 {v}, 총 {y}이면 가능한가요? 일단 가정만요"],
            "what_if",
            **both,
            trial_budget_krw=b,
            trial_gpu_krw=gb,
        )
        yield from add(
            [anchor, confirm, f"전체 {y}, 글카 {v}로 둘 다 변경하겠습니다"],
            "change",
            **work | {"budget_krw": b, "gpu_krw": gb},
        )
        yield from add(
            [anchor, confirm, f"제가 {brand} CPU를 선호해요. 그쪽으로 바꿔주세요"],
            "change",
            **both,
            prefer=[brand],
        )
        yield from add(
            [anchor, confirm, f"잠깐, {one} 지금 얼마에 팔아요?"], "price", **both, items=[one]
        )
        yield from add([anchor, confirm, "남은 예산 좀 알려 주세요"], "recall", **both)
        # Resolve previous choices by rank, maintain only the customer's decision.
        shown = f"첫 후보는 {one}, 두 번째는 {two}입니다."
        start = f"{g}용 글카 추천해줘. 그래픽카드 한도는 {u}"
        gpu = {"gpu_krw": ga, "uses": [game]}
        yield from add([start, shown, "두번째 건 얼마야?"], "price", **gpu, items=[two])
        yield from add([start, shown, "처음 거 재고 있나요?"], "stock", **gpu, items=[one])
        yield from add(
            [start, shown, "그 둘 차이가 뭐야? 추천 확정은 아직"],
            "compare",
            **gpu,
            items=[one, two],
        )
        yield from add(
            [start, shown, "앞에 거 말고 뒤에 걸로 바꿔줘"], "change", **gpu, items=[two]
        )
        yield from add(
            [start, shown, f"2번이랑 {cpu} 조합 호환될까요?"],
            "compatibility",
            **gpu,
            items=[two, cpu],
        )
        yield from add([start, shown, "그거요"], "unclear", **gpu, ask="reference")
        yield from add([start, shown, "첫 번째 VRAM이 어떻게 돼요?"], "spec", **gpu, items=[one])
        yield from add(
            [start, shown, f"한도를 {v}까지 바꾸고 다시 찾아줘"], "change", **gpu | {"gpu_krw": gb}
        )
        yield from add(
            [start, shown, f"첫 번째 걸로 가정하면 {h}에서 돌릴 수 있어?"],
            "what_if",
            **gpu,
            items=[one],
            resolution=res,
        )
        yield from add(
            [start, shown, "둘 말고 다른 그래픽카드 좀 추천해 줘요"],
            "recommend",
            **gpu,
            items=["그래픽카드"],
            exclude=[one, two],
        )
        yield from add(
            [f"{w}할 거라 {p} 남기고 업글하려고요.", "비용은 얼마나 생각하세요?", x],
            "upgrade",
            **work,
            keep=[p],
        )
        yield from add(
            [
                f"{p}는 그대로 둘게요. {w}용으로 {x} 안에서 업그레이드요.",
                confirm,
                f"잘못 썼어요. 남기는 건 {p} 말고 {q}예요",
            ],
            "change",
            **work,
            keep=[q],
        )
        yield from add(
            [
                f"{g} PC 견적 {x}입니다. {brand} 선호해요.",
                confirm,
                f"이제 {brand} 말고 {other} CPU로 바꿔요",
            ],
            "change",
            **common,
            exclude=[brand],
            prefer=[other],
        )
        yield from add(
            [
                f"{w}용으로 {x}입니다. {brand}는 빼주세요",
                confirm,
                f"{brand} 제외 조건은 취소할게요",
            ],
            "change",
            **work,
        )
        yield from add(
            [
                initial,
                confirm,
                f"{h} {hz}Hz예요",
                "확인했습니다.",
                f"주사율 {hz}가 아니고 {hz + 15}입니다",
            ],
            "change",
            **tower,
            resolution=res,
            hz=hz + 15,
        )
        yield from add(
            [initial, confirm, f"목표는 {fps}fps로 해 주세요. 주사율은 몰라요"],
            "change",
            **tower,
            fps=fps,
        )
        # Short replies and counterfactuals, including refusals and ambiguous references.
        yield from add(
            [initial, shown, "아래 거 말인데요. 그걸로 확정 말고 두 개 비교만요"],
            "compare",
            **tower,
            items=[one, two],
        )
        yield from add(
            [initial, shown, f"{two} 말고 {one} 재고부터 봐주세요"], "stock", **tower, items=[one]
        )
        yield from add(
            [initial, shown, "뒤에 나온 거 할인 전 금액 알려줘"], "price", **tower, items=[two]
        )
        yield from add(
            [initial, shown, "이걸로 가면 될까요? 어떤 건지 헷갈리네요"],
            "unclear",
            **tower,
            ask="reference",
        )
        yield from add([initial, shown, "그걸로 해주세요"], "unclear", **tower, ask="reference")
        yield from add(
            [initial, shown, "두 후보는 다 빼고 다시 골라줘"], "change", **tower, exclude=[one, two]
        )
        yield from add(
            [initial, "나머지 부품은 추천한 대로 맞춰드릴까요?", "ㅇㅇ 나머진 알아서 골라줘"],
            "accept",
            **tower,
        )
        yield from add(
            [anchor, "이 조합으로 진행할까요?", "네 지금 제안한 구성 그대로요"], "accept", **both
        )
        yield from add(
            [
                anchor,
                "추천한 구성으로 진행할까요?",
                f"아직 말고요. {one}이랑 {two} 중에 뭐가 유리한지부터요",
            ],
            "compare",
            **both,
            items=[one, two],
        )
        yield from add(
            [anchor, f"총액을 {y}으로 가정해 볼까요?", "아뇨 금액 그대로요. 전부 얼마로 잡았죠?"],
            "recall",
            **both,
        )
        yield from add(
            [
                anchor,
                f"GPU 예산을 {v}로 바꾸시는 건가요?",
                "바꾸면 어떨지 본 거예요. 원래대로라면 잔액은요?",
            ],
            "recall",
            **both,
        )
        yield from add(
            [
                anchor,
                confirm,
                f"그래픽에 {v} 쓴다고 쳐봐요",
                "비교만 해 드릴까요?",
                "응 실제로는 수정하지 마요",
            ],
            "what_if",
            **both,
            trial_gpu_krw=gb,
        )
        yield from add(
            [
                anchor,
                confirm,
                f"만약에 그래픽을 {v} 잡으면요?",
                "바꿀까요?",
                "네 그래픽만 그 금액으로 결정",
            ],
            "change",
            **both | {"gpu_krw": gb},
        )
        yield from add(
            [
                f"{g}용 본체 새로 {x}, 화면은 {h}입니다.",
                confirm,
                f"모니터 보니 {h}가 아니라 {'FHD' if res != 'FHD' else 'QHD'}네요",
            ],
            "change",
            **tower,
            resolution="FHD" if res != "FHD" else "QHD",
        )
        yield from add(
            [
                f"조립할 건데 예산 {x}. {w} 하고요.",
                "앞으로도 같은 용도인가요?",
                f"네. 근데 {g}도 할 거라 그쪽을 우선해줘",
            ],
            "change",
            budget_krw=a,
            uses=[game, w],
        )
        yield from add(
            [
                f"{w}할 컴 조립 견적 주세요. {pref}",
                "한도를 알려 주시겠어요?",
                f"{y} 말고 {x}으로요",
            ],
            "build",
            **work,
            prefer=[pref_key],
        )
        yield from add(
            [f"{cpu}는 재활용해서 {g}하고 싶어요. 총 {x}.", confirm, "그냥 전부 새로 조립해주세요"],
            "build",
            **common,
        )
        yield from add(
            [
                f"{g} 때문에 새 PC 한 대 {x}로 할게요",
                confirm,
                f"아 기존 거에서 {p}만 바꾸는 쪽으로 하죠",
            ],
            "upgrade",
            **common,
            items=[p],
        )
        yield from add(
            [
                f"{p}가 자꾸 고장 나네요.",
                "수리하시려는 건가요?",
                f"수리 말고 새걸로 교체요. {w}용 전체 예산 {x}",
            ],
            "upgrade",
            **work,
            items=[p],
        )
        yield from add(
            [f"{one}을 교체하려 합니다.", "성능 업그레이드인가요?", "아니 불량이라 교환하려구요"],
            "support",
            items=[one],
        )
        yield from add(
            [f"{g}용 부품 좀 추천해줘 예산 {x}", "어떤 부품을 찾으세요?", f"{p}요"],
            "recommend",
            **common,
            items=[p],
        )
        yield from add(
            [f"{p} 한 개 추천해줘", "주 사용처와 전체 예산을 알려주세요.", f"{w} 위주. 합쳐서 {x}"],
            "recommend",
            **work,
            items=[p],
        )
        yield from add(
            f"새 데탑 살건데 {w} 쓸거고 {x} 미만이면 됨 ㅎㅎ {pref}",
            "build",
            **work,
            prefer=[pref_key],
        )
        yield from add(
            f"{cpu} 쓰고 있어요. {one} 달아도 문제 없나여? 사겠다는 건 아님",
            "compatibility",
            items=[cpu, one],
        )
        yield from add(
            [
                f"{w}용 새 PC에 {x} 생각합니다.",
                "추천 구성에 대해 더 궁금한 점이 있나요?",
                f"{cpu} 전력 관련 사양 보고 싶어요",
            ],
            "spec",
            **work,
            items=[cpu],
        )
