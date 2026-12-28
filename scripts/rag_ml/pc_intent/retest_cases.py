"""평가 전용 가상 PC 문의. 상품명은 대화의 지칭 대상이며 가격과 사양을 주장하지 않는다."""

import json
import random
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import pack_intent
import prepare_v2
import prepare_v3
import prepare_v4
import prepare_v5
import run
from scenarios import BOARD, CPU, GAMES, PAIRS, PARTS, WORK
from scenarios_v2 import hangul

SEED = 2026122401
COUNTS = {"route": 194, "plan": 863}
TRAIN = [*pack_intent.TRAIN, 10567]
DISKS = ["SN850X", "990 PRO", "980 PRO", "KC3000", "P44 Pro", "970 EVO Plus"]
OPTIONS = [*CPU, *DISKS, *sorted({x for pair in PAIRS for x in pair})]
COMPARE = [
    *PAIRS,
    *zip(CPU[::2], CPU[1::2], strict=True),
    *zip(DISKS[::2], DISKS[1::2], strict=True),
]
REQUESTS = {
    "spec": "정확한 제원은 어느 표를 봐야 하나요|제품에 들어간 세부 사양을 읽어 주세요|규격을 항목별로 안내받을래요|세부 스펙을 확인하고 싶어요|기본 제원만 간단히 짚어줘",
    "price": "한 개 살 때 카드 결제 금액은요|지금 붙어 있는 가격표를 볼 수 있을까요|당장 산다면 지불할 제품값은 얼마죠|부품 자체의 판매가는 어떻게 돼|배송비 빼고 개당 단가가 궁금해요",
    "stock": "오늘 찾아갈 수 있는 재고가 있나요|품절이 풀렸는지 확인 부탁해요|바로 보낼 물량이 남아 있는지 봐줘|지금 몇 개나 남았을까요|매장에 실물 여분이 있으면 알려줘요",
    "support": "고장이 의심되는데 점검은 어느 쪽으로 맡기죠|작동을 안 해서 수리 의뢰하고 싶어요|불량인지 검사받을 접수처를 찾고 있어요|보증 기간 수리 요청은 어디로 넣나요|설치한 뒤 인식이 안 돼서 AS 받으려고요",
    "compatibility": "함께 쓸 때 규격이 안 맞는 부분이 있나요|조립해도 정상 인식되는 조합인지 봐 주세요|둘이 물리적으로 맞는지 확인 부탁해요|같이 장착할 수 있는지만 궁금해요|서로 호환되는 조합이 맞을까요",
    "compare": "성능 차이가 큰지 나란히 볼래요|서로 어떤 점이 다른지 정리해 주세요|둘의 장단점을 대조해 주실래요|두 모델 비교한 결과가 궁금해요|한쪽이 다른 쪽보다 얼마나 빠를까요",
    "recommend": "가성비 괜찮은 제품을 골라 주세요|쓸 만한 모델 하나만 짚어 줄래요|살 만한 걸로 추천 부탁해요|지금 사기 좋은 후보를 추려줘|선택지가 많아서 하나 추천받고 싶어요",
}


def pick(rng, phrases):
    return rng.choice(phrases.split("|"))


def cash(rng, won):
    return rng.choice(
        (f"{won:,}원", f"{won // 10000}만 원", f"{hangul(won // 10000)}만원")
    )


def request(rng, intent, task, multi):
    label = {"intent": intent}
    purpose, use = rng.choice(GAMES + [(x, x) for x in WORK])
    part = rng.choice(PARTS)
    item = rng.choice(OPTIONS)
    value = rng.randint(125, 320) * 10000
    cap = cash(rng, value)
    user = pick(
        rng,
        "이번에|잠깐만요.|상담받을 게 있어요.|한 가지만요.|궁금한 게 있는데|먼저|다른 건 됐고|여기서|지금|",
    )
    if intent in REQUESTS:
        action = pick(rng, REQUESTS[intent])
        if intent in ("compatibility", "compare"):
            a, b = (
                (rng.choice(BOARD), rng.choice(CPU))
                if intent == "compatibility"
                else rng.choice(COMPARE)
            )
            if rng.randrange(2):
                a, b = b, a
            label["items"] = [a, b]
            context = f"{a} 그리고 {b}" if rng.randrange(2) else f"{a}, {b} 두 가지"
        elif intent == "recommend":
            price = rng.randint(14, 82) * 10000
            context = f"{purpose}용 {part}"
            label.update(items=[part], uses=[use])
            if rng.randrange(4):
                context += f" 예산은 {cash(rng, price)}까지예요"
                label["budget_krw"] = price
            else:
                context += " 예산은 미정이에요"
                label["ask"] = "budget"
        else:
            label["items"] = [item]
            context = item
        topic = pick(
            rng, "관련해서요|문의할게요|얘기예요|쪽을 여쭤볼게요|건으로 왔어요"
        )
        first = (
            f"{user} {context} {topic}."
            if intent != "recommend"
            else f"{user} {context}."
        )
        if (
            multi
            and intent in {"spec", "price", "stock", "support"}
            and rng.randrange(2)
        ):
            a, b = rng.choice(COMPARE)
            which = rng.randrange(2)
            first = f"{user} {a}하고 {b} 둘을 봤어요."
            label["items"] = [[a, b][which]]
            action = ("먼저 말한 쪽은 " if which == 0 else "뒤에서 말한 쪽은 ") + action
        turns = (
            [first, "어느 부분을 보실까요?", action]
            if multi
            else [first + " " + action]
        )
        return turns, label if task == "plan" else {"intent": intent}

    scope = rng.choice(("tower", "with_monitor"))
    scope_words = (
        pick(rng, "화면 빼고 본체만|모니터는 제외한 본체|본체 단품")
        if scope == "tower"
        else pick(rng, "화면까지 묶어서|모니터 포함해서|본체와 모니터 세트로")
    )
    label.update(uses=[use], scope=scope, budget_krw=value)
    first = rng.choice(
        [
            f"{purpose}용으로 {scope_words} {cap} 한도예요.",
            f"{cap} 안에서 {scope_words} 살게요. 주로 {purpose} 합니다.",
            f"주 용도는 {purpose}, {scope_words} 쓸 돈이 {cap}입니다.",
            f"한도부터 말할게요. {cap}이고 {purpose}에 씁니다. 범위는 {scope_words}요.",
            f"우선 {scope_words} 맞출 생각이에요. {purpose} 때문에 알아보고 있고 {cap}까지만요.",
            f"{purpose} 작업실에 들일 겁니다. {scope_words} 생각한 액수는 {cap}쯤 돼요.",
        ]
    )
    prompt = "추가로 어떤 걸 확인할까요?"
    if intent == "build":
        last = pick(
            rng,
            "새 조립 PC 견적을 처음부터 짜 주세요|신규 데스크톱 부품 구성을 잡아줘|완전히 새 컴퓨터를 한 대 조립할래요|새 PC를 조립 주문하려고요",
        )
        if use in {g[1] for g in GAMES}:
            hz = rng.choice([144, 165, 180, 240])
            fps = rng.choice([60, 90, 120])
            last += f". QHD {hz}Hz에서 목표는 {fps}fps예요"
            label.update(resolution="QHD", hz=hz, fps=fps)
    elif intent == "upgrade":
        label = {"intent": intent, "uses": [use], "items": [part]}
        first = rng.choice(
            [
                f"원래 {purpose} 할 때 쓰던 데스크톱이 요즘 느려요.",
                f"{purpose}용으로 쓰고 있는 컴퓨터 부품을 바꿀까 합니다.",
                f"갖고 있는 PC를 손보려고요. 용도는 여전히 {purpose}예요.",
            ]
        )
        last = (
            pick(
                rng,
                "새로 사지 않고 교체할 건|성능을 더 끌어올리고 싶은 부품은|지금 본체에서 업그레이드하려는 쪽은",
            )
            + f" {part} 하나예요."
        )
        if part == "그래픽카드":
            gpu = rng.randint(35, 99) * 10000
            last += f" 그래픽 한도는 {cash(rng, gpu)}입니다."
            label["gpu_krw"] = gpu
        else:
            last += " 교체 비용은 아직 못 정했어요."
            label["ask"] = "budget"
    elif intent == "change" and rng.randrange(3) == 0:
        held = rng.choice(PARTS[:-1])
        first += f" 기존 {held} 그대로 쓰고 흰색으로 부탁해요."
        last = pick(
            rng,
            "색만 블랙으로 바꿔 주세요|흰색 취소하고 검정으로 확정할게요|방금 말한 색 대신 검은색으로 반영해줘",
        )
        label.update(keep=[held], prefer=["블랙"])
    elif intent in ("change", "what_if"):
        trial = intent == "what_if"
        new = value + rng.choice([-240000, 130000, 310000])
        if rng.randrange(2):
            gpu = rng.randint(30, 75) * 10000
            first += f" 이 중 글카는 {cash(rng, gpu)}으로 정했어요."
            label["gpu_krw"] = gpu
            new = gpu + rng.choice([-60000, 120000, 230000])
            name = "그래픽카드 금액만"
            field = "gpu_krw"
        else:
            name = "전체 예산을"
            field = "budget_krw"
        if trial:
            last = rng.choice(
                [
                    f"아직 바꾸진 말고 {name} {cash(rng, new)}으로 가정하면 어떨지 볼까요?",
                    f"비교만 할게. 만약 {name} {cash(rng, new)}까지 쓴다면 무엇이 달라져?",
                    f"{name} {cash(rng, new)}으로 잡는 경우도 궁금해요. 원래 견적은 놔두세요.",
                    f"확정은 나중에 할 테니 {name} {cash(rng, new)}으로 시뮬레이션해 봐요.",
                ]
            )
            field = "trial_" + field
        else:
            last = rng.choice(
                [
                    f"수정할게요. {name} {cash(rng, new)}으로 최종 반영해 주세요.",
                    f"마음이 바뀌었어요. {name} {cash(rng, new)}까지로 정정할래요.",
                    f"{name} {cash(rng, new)}으로 다시 잡아줘. 이걸로 확정이야.",
                ]
            )
        label[field] = new
    elif intent == "recall":
        if rng.randrange(2):
            a, b = rng.sample(PARTS[:-1], 2)
            first += f" 기존 {a}하고 {b} 두 개는 계속 쓸 거예요."
            label["keep"] = [a, b]
            last = pick(
                rng,
                "따로 사지 않기로 했던 게 뭐였죠|제가 챙겨 오기로 한 부품 두 개 다시 짚어줘|재사용한다고 전한 품목을 다시 불러주세요",
            )
        else:
            last = pick(
                rng,
                "제가 정해 둔 한도랑 용도를 읽어주세요|아까 얘기했던 구매 범위랑 총액이 뭐였죠|지금까지 정했던 조건을 다시 확인할래요",
            )
    elif intent == "accept":
        prompt = "조건에 맞는 구성 한 가지를 제안드렸어요."
        last = pick(
            rng,
            "다른 안은 필요 없고 이대로 결정할게요|그대로 제 견적에 반영해 주세요|제안해 주신 조합으로 최종 선택하겠습니다|추천안 그대로 담을게요|네 방금 그 구성 확정해줘",
        )
    elif intent == "unclear":
        last = pick(
            rng,
            "어제 봤던 거 두 번째로 해주세요|그중 작은 거 있죠 그게 좋아요|아까 거기 있던 걸로 바꿀래요|이전에 본 대안 중 마지막 걸로 할래|그 옆에 있던 걸 골라 줘요",
        )
        label["ask"] = "reference"
    else:
        raise ValueError(intent)
    return ([first, prompt, last] if multi else [first + " " + last]), label


def prior_index():
    index = prepare_v2.InputIndex()
    # 원본은 건드리지 않고 중복 검사에 필요한 과거 분할만 임시로 복원한다.
    with TemporaryDirectory(dir=run.DATA.parent) as temp, redirect_stdout(None):
        dirs = [Path(temp) / f"intent-v{i}" for i in range(1, 6)]
        dirs[0].symlink_to(run.DATA, target_is_directory=True)
        prepare_v2.build(dirs[0], dirs[1])
        prepare_v3.build(dirs[1], dirs[0], dirs[2])
        prepare_v4.build(dirs[2], dirs[3])
        prepare_v5.build(dirs[3], dirs[4])
        for folder, size in zip(dirs, TRAIN, strict=True):
            splits = run.check(folder)
            if len(splits["train"]) != size:
                raise ValueError("역대 학습량 변경")
            for rows in splits.values():
                for row in rows:
                    index.insert(row, reference=True)
    for line in run.HERE.joinpath("blind.jsonl").read_text("utf8").splitlines():
        index.insert(json.loads(line), reference=True)
    return index


def generate(index):
    rng = random.Random(SEED)
    rows = []
    for task, labels in [("route", run.ROUTES), ("plan", run.INTENTS)]:
        each, extra = divmod(COUNTS[task], len(labels))
        for pos, intent in enumerate(sorted(labels)):
            for i in range(each + (pos < extra)):
                multi = task == "plan" and (
                    intent in {"accept", "change", "recall", "unclear", "what_if"}
                    or i % 2 == 0
                )
                for _ in range(500):
                    turns, label = request(rng, intent, task, multi)
                    row = {
                        "task": task,
                        "turns": [x.strip() for x in turns],
                        "target": label,
                    }
                    if not run.valid(label, task):
                        raise ValueError("정답 스키마")
                    if index.insert(row):
                        rows.append(row)
                        break
                else:
                    raise ValueError((task, intent, i, "독립 문항 부족"))
    rng.shuffle(rows)
    return [{"id": f"intent-{i:04}", **r} for i, r in enumerate(rows)]
