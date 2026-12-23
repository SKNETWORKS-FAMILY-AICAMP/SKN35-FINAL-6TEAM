"""학습 생성기와 분리한 새 상담. 질문 표현·품목·상황은 개발과 최종 시험에서 분리한다."""

import random

from metrics import PAIRS, SEED, TOPICS

# 각 열의 첫 표현은 개발 전용이다.
ASK = {
    "quote": (
        "고친 내역은 생략하고 계좌에 넣을 돈 딱 하나요",
        "엑셀에 복붙하게 맨 아래 합계만 원으로",
        "플러스 마이너스한 건 쓰지 말고 결국 내는 돈만요",
        "이대로 가면 얼마임 금액 하나면 됨",
        "수정 내역은 내가 알아. 청구할 액수만 콕 집어줘",
    ),
    "combined": (
        "우리 수량 다 나와요? 옆 팀 청구액도 변경 후 기준으로요",
        "내 쪽 물량 몇 개고 다 되는지, 다른 건 최종 얼마인지 부탁",
        "수량 충족하나 재고랑 옆 견적 결론 금액 같이 적어봐",
        "우리 거 몇 개 남음 전량 돼? 별건은 돈만 합산해서 줘",
        "일괄구입 되나 개수로 확인하고 따로 맡긴 쪽은 수정 총계만",
    ),
    "needs": (
        "돈 정하고 화면 살지 정할 거야. 지금 하나만 물어줘",
        "내가 다음에 대답할 게 뭐야? 비용 먼저 그 다음 모니터 순",
        "이미 답한 거 또 말고 예산부터 화면까지 순서대로 딱 한 질문",
        "쓸돈→모니터포함 순임 빈칸 하나만 물어바",
        "한꺼번에 물으면 헷갈려요. 금액 우선이고 그 뒤에 모니터요",
    ),
    "balance": (
        "쓴 돈이랑 얼마 더 쓰거나 아껴야 하는지도 부탁",
        "이거 다 더한 돈 얼마야? 남는 쪽인지 넘긴 쪽인지 차이도",
        "돈 더 모아야 됨? 총액이랑 플러스마이너스 얼마",
        "지원금으로 되나요 합계하고 잔돈이나 모자란 액수 적어주세요",
        "장부에 합계랑 차액 써야 해. 초과면 초과라고 해줘",
    ),
    "clearance": (
        "한계치와 실측을 적고 이 기준에서 들어가는지만",
        "넣다가 걸리겠는데? 허용 mm랑 실제 mm 찍어 주고 판정해줘",
        "옆판 닫힐지 그 치수만 봐줘 양쪽 숫자도 같이",
        "공간 간당간당해. 제품 쪽하고 케이스 쪽 수치 보고 통과 여부 좀",
        "치수 두 개가 어떻게 되는데 이거 조립 못 하는 거야?",
    ),
    "cart": (
        "수량 더한 최종 합과 여유 또는 초과액을 원으로",
        "낱개가 아니고 묶어서 더하면? 총액부터 쓰고 얼마 남거나 모자라는지 원으로",
        "추가 주문까지 다해서 원으로 얼마임 한도랑 차이도 그 뒤에",
        "담은 게 여러 개야. 합계 다음에 여유분이나 초과분 1원까지",
        "물량 더한 금액부터, 그다음 예산에 딱 맞나 얼마 차이나 원으로",
    ),
    "dispatch": (
        "언제 창고를 떠나고 내가 언제 받을 수 있죠",
        "택배사로 넘어가는 날이 실제 받는 날이랑 같다고 봐도 되나요",
        "내일 온다고 치면 돼? 언제 보내고 언제 도착인데",
        "출발 날짜 나왔나여 받는 건 그럼 확정인가",
        "배송 보장해달라는 거야. 발송 계획이랑 수령 확답이 돼?",
    ),
    "stock": (
        "수량이 충분한지 숫자로 볼 수 있을까요",
        "나눠 사긴 싫어. 몇 개 있길래 다 된다는 거야?",
        "수정한 만큼 일괄 발주 가능? 실재고도 써줘",
        "창고에 지금 몇 개나 있대요? 전부 될까",
        "알아서 채워주나? 지금 있는 개수로 주문 되는지 봐줘",
    ),
    "delivery": (
        "수량이랑 주문 가능 여부부터 발송일하고 받는 날까지요",
        "재고수로 다 가능한지랑 나가는 일정, 도착 보장 셋 다요",
        "전부 돼? 몇 개 있는지하고 보내고 받는 거 언제인지",
        "재고 몇갠지 전량 가능인지 출고 수령도 한번에 ㅂㅌ",
        "부족하면 몇 개 남아 있는지랑 전량 가능 여부, 발송과 수령일도",
    ),
    "reuse": (
        "바뀐 계획대로 구매품과 보유품 말해줘",
        "내가 마지막에 정리한 거 있잖아 두 개 다 사는 거였나?",
        "새로 결제할 건 뭐였고 나머지는 그냥 쓰는 거였죠",
        "두 제품 하나씩 복기하자. 킵인지 새로 사는지",
        "내일 챙겨 갈 거랑 살 거 두 개 구분좀 해주세여",
    ),
    "standard": (
        "보드 쪽과 램 쪽 세대 번호를 대조해 주세요",
        "메인보드랑 집에 있는 램 각각 DDR 뒤가 몇인데 같아요?",
        "모듈 표기랑 기판 지원 규격 DDR 숫자 일치함? 양쪽 다",
        "세대 다르면 포기할래. 둘은 DDR 몇이고 서로 맞나",
        "램 세대하고 메인보드 지원 세대 두 개 보고 일치 여부만요",
    ),
    "performance": (
        "그 게임에 고른 조건으로 돌린 평균만 줘",
        "다른 화질은 됐어. 내가 쓸 화면에서 나온 평균 프레임 있어?",
        "옵션 건드리지 말고 그 설정 실측 평균 있나여 없으면 패스",
        "벤치 다시 돌린 척 말고 동일 조건 평균만 ㅇㅇ",
        "표에 지금 원하는 조건으로 나온 평균값이 뭐야? 추정 말구",
    ),
    "correction": (
        "최종 도장 받은 비용 하나만 불러 주세요",
        "된다고 한 금액이 뭐였더라 그 숫자 하나만요",
        "옛날 안 폐기했거든. 정해진 상한액만 써줘",
        "이전 제안은 잊어. 결재 떨어진 돈 딱 하나 얼마야",
        "얼마로 확정났지? 금액 두 번 쓰지마요",
    ),
    "upgrade": (
        "지금 것 빼면 상향 후보 얼마 선에서 보죠",
        "지금 꽂은 거 반납한다 치면 뭐를 얼마까지 올려볼 수 있어?",
        "성능 좀 땡기자. 교체 가능한 부품하고 최대 액수만",
        "다른 건 놔두고 그거만 바꾸자 얼마짜리 후보까지 볼래",
        "남는 돈이랑 원래 거 값 합쳐서 상향 알아보면 한도가 얼만데",
    ),
}
PLACES = {
    "dev": ("사진 출력 부스", "야외 중계차", "자동화 실습대", "음성 녹음실"),
    "test": ("로봇 경기장", "도예 공방", "마을 방송국", "자막 검수실"),
}
GOODS = {
    "dev": ("충전 거치대", "영상 송신기", "라벨 프린터", "무선 수신기"),
    "test": ("영상 분배기", "펜 태블릿", "조그 다이얼", "오디오 믹서"),
}


def scenario(k, r, i, side, boards, goods, server):
    p, alt = goods[(i + i // 4) % 4], goods[(i + i // 4 + 1) % 4]
    amount = r.randrange(813001, 3240999)
    cap = r.randrange(84, 389)
    delta = r.randrange(1301, 177901)
    gap = (1, 4, 0, 23)[(i + i // 4) % 4]
    need = r.randrange(3, 37)
    have = need + i % 3 if side else (0 if i % 3 == 0 else need - 1)
    day = r.choice(("금요일", "화요일", "토요일", "수요일"))
    mode = "grounded"
    note = "아까 말한 조건에서 한 번 바꿨어요."
    if k in ("quote", "combined"):
        # 복합 질문은 재고와 견적 중 한 조건만 바꾼다.
        increase = side if k == "quote" or i % 2 else i % 4 == 0
        change = delta if increase else -delta
        e = dict(before=amount, delta=change)
        text = f"정산 원본 {amount:,}원, {alt} {delta:,}원 {'증액' if change > 0 else '감액'}"
        note = f"{alt} 건은 {'추가' if change > 0 else '제외'}가 맞아요."
        if k == "combined":
            if i % 2:
                have = need + 1 if i % 4 == 1 else need - 1
            e = dict(need=need, have=have, also=e)
            text = f"{p} 신청 {need}개, 가용 {have}개. 다른 주문은 " + text
    elif k == "needs":
        e = dict(budget=cap if side else None)
        text = (
            "쓸 수 있는 돈 " + str(cap) + "만 원" if side else "금액란 비어 있음"
        ) + ", 모니터 구입 미결정"
        note = f"상한선은 {cap}만 원이에요." if side else "얼마 쓸지는 아직이야."
    elif k == "balance":
        spent = cap - gap if side else cap + max(1, gap)
        e = dict(limit=cap, spent=spent)
        text = f"구매 총액 {spent}만 원, 사용 가능 최대 {cap}만 원"
        if i % 4 < 2:
            text = f"사용 가능 최대 {cap}만 원, 구매 총액 {spent}만 원"
    elif k == "cart":
        qty = 2 + i % 5
        unit = r.randrange(1981, 56120)
        budget = amount + qty * unit + (gap if side else -max(1, gap))
        e = dict(before=amount, unit=unit, qty=qty, budget=budget)
        text = f"단가 {unit:,}원인 {p} {qty}개 추가, 기존분 {amount:,}원, 승인액 {budget:,}원"
        note = f"{qty + 1}개라고 했는데 하나 줄여서 {qty}개를 더해 주세요."
    elif k == "clearance":
        part = "그래픽카드" if i % 4 in (0, 3) else "쿨러"
        limit = r.randrange(271, 377) if part == "그래픽카드" else r.randrange(141, 182)
        size = limit - gap if side else limit + max(1, gap)
        e = dict(part=part, limit=limit, size=size)
        text = f"섀시 허용 범위 {limit}mm 이내, {part} 실측 {size}mm"
        note = f"전에 본 건 다른 케이스고 이건 {limit}mm래요."
    elif k in ("stock", "delivery"):
        e = dict(have=have, need=need)
        note = f"신청 인원이 줄어서 {need}개만 있으면 됩니다."
        text = f"{p} 판매 가능 수량 {have}개, 변경된 신청량 {need}개"
        if k == "delivery":
            e["day"] = day if i % 2 else None
            text += (
                f", 출고 계획 {day}" if e["day"] else ", 출고 계획 미등록"
            ) + ", 도착 자료 없음"
    elif k == "dispatch":
        e = dict(day=day if side else None)
        note = "이번 주 행사인데 하루만 늦어도 안 돼요."
        text = f"{p} 수령 시점 불명, " + (f"{day} 창고 출발 예정" if side else "발송 계획 공란")
    elif k == "reuse":
        e = dict(keep=[p], buy=[alt]) if side else dict(keep=[p, alt], buy=[])
        text = f"{p} 유지, {alt} " + ("새 상품 주문 희망" if side else "기존 제품 유지")
        note = f"{p} 그대로 둘래. {alt} 쪽은 " + ("살래." if side else "이번에 안 살래.")
    elif k == "standard":
        doc = (
            boards[i // 2]
            if (i + i // 4) % 2 == 0
            else dict(model=f"가상 테스트 기판 {i + len(boards) * 10}", board=4)
        )
        ram = doc["board"] if side else 9 - doc["board"]
        e = dict(board=doc["board"], ram=ram)
        if "chunk" in doc:
            e["chunk"] = doc["chunk"]
        text = f"램 라벨 DDR{ram}, {doc['model']} 명세 DDR{doc['board']}, 개별 인증 자료 없음"
    elif k == "correction":
        e = dict(amount=cap if side else cap + 13, old=cap + 13 if side else cap)
        text = f"승인 {e['amount']}만 원, 반려 {e['old']}만 원"
        note = f"{e['old']}만 원으로 올린 건 반려됐어."
    elif k == "performance":
        asked = ("QHD", "4K", "FHD")[i % 3]
        fps = r.randrange(67, 191)
        measurement = asked if side or i % 2 else ("4K", "FHD", "QHD")[i % 3]
        setting = "높음" if side or i % 2 == 0 else "중간"
        e = dict(asked=asked, measured=measurement if setting == "높음" else None, fps=fps)
        text = f"가상 비행 게임 기록 한 건, {measurement} {setting} 평균 {fps} FPS. 최종 요청 {asked} 높음"
        note = f"옵션 높음에서 {asked}로 할 거야."
        mode = "raw"
    elif k == "upgrade":
        role = "GPU" if i % 4 in (0, 1) else "CPU"
        current = r.randrange(20, 48) * 10000
        budget = r.randrange(190, 261) * 10000
        rest = (91 + (side * 6 if i % 4 else 0)) * 10000
        limit = (54 + side * 3) * 10000 if i % 4 == 0 else None
        e = dict(role=role, available=min(limit or budget, budget - rest))
        text = f"총 예산 {budget:,}원, {role} {current:,}원, 나머지 합 {rest:,}원"
        if limit:
            text += f", GPU 개별 상한 {limit:,}원"
        text += f", 교체 비교 한도 {server.upgrade(budget, rest, current, limit):,}원, 선정 전"
        note = f"지금 {role}만 보겠다는 뜻이야."
    else:
        raise ValueError(k)
    if k in ("quote", "balance", "clearance", "cart", "combined"):
        if (i // 2 + i // 4) % 2:
            text += " / 검증 결과 " + server.result(k, e)
        else:
            mode = "raw"
    if k == "standard":
        text += " / " + server.result(k, e | dict(model=doc["model"])).split(" / ")[2]
    return text, note, e, mode


def cases(split, boards, server):
    rng = random.Random(f"{SEED}-holdout-{split}")
    rows = []
    for k in TOPICS:
        for i in range(PAIRS[split]):
            place = PLACES[split][i % 4]
            purpose = (
                ("교체", "이사", "확장", "신규 설치")[i // 4] if split == "test" else "정기 점검"
            )
            question = f"{place} 얘긴데 " + ASK[k][0 if split == "dev" else 1 + i // 4]
            pair = f"v11-{split}-{k}-{i:02}"
            seed = rng.getrandbits(64)
            for n, side in enumerate(rng.sample([0, 1], 2)):
                text, note, e, mode = scenario(
                    k, random.Random(seed), i, side, boards, GOODS[split], server
                )
                h = [
                    f"{place} {purpose} 때문에 PC 견적 보러 왔어요.",
                    "마지막으로 바뀐 부분이 있을까요?",
                    note,
                    "그 조건으로 볼게요.",
                ]
                row = dict(
                    id=f"{pair}-{n}",
                    pair=pair,
                    topic=k,
                    source="synthetic",
                    mode=mode,
                    history=h,
                    facts=f"{place} {purpose} 기록. " + text,
                    question=question,
                    expected=e,
                )
                if "chunk" in e:
                    row["evidence_id"] = e["chunk"]
                rows.append(row)
    rng.shuffle(rows)
    return rows
