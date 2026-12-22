"""검증과 시험 전용 상담 시나리오. 학습 조건·질문·답안 생성기를 사용하지 않는다."""

import random

from rubric import PAIRS, TOPICS

# 검증은 첫 문구, 시험은 뒤의 일곱 문구를 서로 다른 여섯 업무 상황에 적용한다.
ASK = {
    "quote": (
        "바뀐 청구액 하나만 답해주실 수 있겠어요?",
        "송금하려고. 수정본에서 실제로 보낼 돈 한 가지만 읽어줘.",
        "정정분까지 감안한 청구서 마지막 줄 액수만 적어 줘.",
        "중간에 뭐가 들었는지는 빼고 최종 결제 예정 금액만 ㅂㅌ",
        "수정한 다음의 총경비만 필요해여. 예전 금액은 적지 마세요.",
        "보고서 총계 칸에 한 숫자만 써야 돼요. 뭐라고 쓸까요?",
        "정산표 가져왔는데 단가 말고 최종 지출액 하나만 뽑아주세요.",
        "변경 전표를 반영한 합계가 얼마임? 한 금액만.",
    ),
    "balance": (
        "전체 지출과 여분 또는 초과분을 각각 만 원으로 짚어주세요.",
        "예산 안에 끝날까요? 다 합친 가격, 남거나 모자라는 돈도 주세요.",
        "총비용하고 한도 차이 둘 다! 오버면 오버라고 적어줘.",
        "결재받은 돈에서 얼마 쓰고 얼마 남는겨? 모자라도 액수 알려줘.",
        "추경이 필요할지 보려고요. 지출 총계와 잔액이나 부족분 부탁해요.",
        "합산한 돈과 예산을 대조해 주세여. 차액 방향, 액수도요.",
        "지금까지의 총액이랑 책정한 금액과의 차이가 어떻게 돼?",
        "다 더하면 얼마쯤이야? 배정액에서 남든 넘든 차액도 써 줘.",
    ),
    "cart": (
        "추가 수량까지 반영해 새 총액 먼저, 예산 차이를 그 뒤에 원 단위로 적어 주세요.",
        "한 개 값이래. 수량만큼 다 담은 합계부터 말하고 예산에서 남거나 넘는 액수도 원으로 줘.",
        "증량 견적 결제 총액을 먼저요. 그다음 남는 돈이나 모자란 돈도 1원까지요.",
        "갯수 맞게 더했을 때 총액→잔액 순으로 원 단위 부탁. 오버면 부족분 적어줘.",
        "그 수량 전부 추가한다 치고 합계랑 남거나 넘는 금액 순서대로 원으로요.",
        "다 포함하면 얼마? 그 뒤에 지원금과의 차액도 원화로 남는지 넘는지 적어 줘.",
        "추가분까지 넣은 총비용부터 원 단위로요. 한도에는 얼마나 여유가 있거나 부족한가요?",
        "원래 금액에 전부 얹은 합을 먼저, 정한 예산과 비교한 차액을 다음에 원 단위로 써줘.",
    ),
    "stock": (
        "당장 한꺼번에 살 수 있는지 수량으로 답해주세요.",
        "입고 알림 신청 전에 물어봐요. 지금 있는 개수로 다 살 수 있죠?",
        "재고 몇 갠데? 내가 고친 수량만큼 한 번에 돼?",
        "일부만 보내면 안 돼요. 현재 개수와 전부 주문할 수 있는지요.",
        "창고수량확인좀여 지금 다 주문할수있음?",
        "일괄로 구해야 해요. 남아 있는 개수랑 충분한지 알려주세요.",
        "당일에 전부 확보 가능한 수량인지 몇 개 남았는지도 적어 줘.",
        "정정한 수량 한 번에 주문 ㄱㄴ? 보유 개수도.",
    ),
    "dispatch": (
        "발송 예정 날짜와 도착일 보장 가능 여부를 구분해주실래요?",
        "알겠고 택배 넘기는 날은 언제야? 그날까지 온다는 보증도 돼?",
        "출발하는 날이랑 제가 손에 쥐는 날, 둘 다 약속할 수 있나요?",
        "받는 날짜까지 확답해 줘요. 출고는 언젠지도요.",
        "보내는 일정 알려주세여 도착은 늦어도 그날로 고정인가여",
        "송장 찍히는 시점이랑 실제 도착이 각각 잡혔는지 써주세요.",
        "출고예정일 확인 ㅂㅌ 그리고 그전에 온다고 장담 가능?",
        "당신이 정해 줘요. 나가는 날하고 받는 날 중에 확인된 내용이 뭔가요?",
    ),
    "delivery": (
        "전량 구매 가능한지 재고 수량, 발송 일정과 도착 보장도 확인 바랍니다.",
        "몇 개 남은 거죠? 다 주문 가능함? 출고일과 수령 보장도 같이요.",
        "재고로 한 번에 되는지 몇 개 있는지, 나가는 날과 도착할 날도 알려 줘.",
        "남은개수로 전부됨? 출발하는 날짜랑 언제올지도 궁금함",
        "물량 몇 개 있어요? 다 살 수 있으면 발송이랑 도착까지 확정된 건가요?",
        "재고가 몇 개고 최종 요청분 전부 커버되나, 발송 예정과 도착 보장도 궁금해요.",
        "출고랑 집에 오는 날 각각 확인하고 전량 구매 여부도 재고 수로 말해줘.",
        "현재 수량 및 전부 구입 가능 여부, 출고일과 수령일 확정을 한꺼번에 답해 주세요.",
    ),
    "performance": (
        "마지막으로 말한 해상도의 측정 평균만 부탁해요. 없다면 없다고요.",
        "새로 고른 화질에서 잰 평균 프레임 있나요? 다른 조건 수치는 필요 없어요.",
        "그 해상도에서 실제로 평균 몇 프렘? 없으면 예상치 넣지 마.",
        "화면 바꿨을 때 평균 FPS요. 기록 없으면 숫자 안 써도 됩니다.",
        "평균 측정치가 있으면 그 값만요. 해상도 바꿔서 짐작하지는 마세요.",
        "벤치 실측표에 요청한 해상도 평균 몇이라고 적혀있어? 없으면 없다고.",
        "마지막 화질 평균fps좀. 못찾으면 수치 안줘두됨.",
        "내가 쓰려는 화면에서 평균 얼마 나왔대? 다른 화면 프레임은 빼줘.",
    ),
    "needs": (
        "한도 다음은 모니터 범위겠죠. 안 끝낸 항목 하나를 먼저 질문해 주세요.",
        "돈 얘기 했으면 화면도 살지 물어봐. 아니면 돈부터 묻고. 하나씩.",
        "예산 먼저, 그 뒤에 모니터 포함 순서예요. 남은 질문 한 개 해주세요.",
        "한도랑 모니터 범위 중 빼먹은 거 물어줘. 예산 우선이고 한 질문만.",
        "지출 상한부터 정하고 화면은 그 뒤에 볼게요. 미정인 조건 하나 여쭤보세요.",
        "금액 다음에 디스플레이 포함인지 확인해주세여. 정한 건 넘기고 딱 하나씩!",
        "먼저 돈, 그리고 모니터. 다음에 내가 답할 질문 하나만 골라줘.",
        "예산 확인이 일순위, 화면 포함이 이순위. 아직 필요한 질문 한 개만 해요.",
    ),
    "reuse": (
        "두 물건 모두 어디에 분류했죠? 계속 쓸 것과 새로 살 것 기준으로요.",
        "내가 결제하려는 부품이랑 그대로 두려는 것 정리해 줘. 둘 다 놓치지 말고.",
        "두 개 중 어느 쪽을 남긴다고 했죠? 살 것까지 하나씩 복기해주세요.",
        "최종안만요. 각각 그대로 쓰는 건지 교체하는 건지 기억해?",
        "얘기하다 헷갈림. 말한 두 개 각각 구입인지 재활용인지 구분좀.",
        "둘 다 새로 주문해야 되나요? 제 마지막 말 기준으로 항목별로 확인해 주세요.",
        "쓸 거랑 새로 들일 거 두 가지 다 짚어주실래여?",
        "짐 목록이 바뀌었어. 두 부품 중 남기는 거랑 사는 거 알려줘.",
    ),
    "clearance": (
        "숫자 두 개로 비교해 장착 가능 여부까지 확인해주세요.",
        "케이스 안에 다 들어가나? 한도랑 제품 mm도 빠뜨리지 마.",
        "설명서 숫자랑 실물 수치를 나란히 놓고 통과인지 판단해줘.",
        "폭 말구 그쪽 치수만요. 실측과 제한이 몇이고 들어가여?",
        "열어보기 전에 치수로 판단하고 싶어요. 제한과 크기를 써서 판정해 주세요.",
        "공간이 딱 맞아도 괜찮습니다. 두 값 포함해서 치수상 어떤지요.",
        "수치 읽은 게 맞나 봐줘. 몇 mm까지 되고 이건 몇이라 되는 거야, 안 되는 거야?",
        "두 수치 각각 얼마고 케이스 간섭 없이 그 기준엔 합격하나요?",
    ),
    "correction": (
        "마지막 확정액 한 숫자로 정리해 주세요.",
        "비교안 지워. 결재 통과한 금액 한 개만.",
        "지금 유효한 예산만 얼마인지 말해줘. 폐기한 건 언급 금지.",
        "결재선에서 정한 돈 얼마야? 폐기한 숫자는 적지마.",
        "서명까지 끝난 상한 하나만 복사할 수 있게 써주세요.",
        "수정된 최종 집행 한도 하나만요. 이전 액수 빼고.",
        "확정한 게 뭐였찌? 확정 예산 하나만 적어줘.",
        "지출 한도 하나만 딱. 2개 다 쓰면 헷갈려요.",
    ),
    "standard": (
        "DDR 기준만 볼 때 보드와 메모리 세대가 일치합니까? 각각 적어주세요.",
        "판매자가 다 된다는데 보드랑 램의 DDR 규격을 하나씩 써서 세대만 봐 주세요.",
        "두 쪽에 적힌 세대만으로 같다고 볼 수 있어? 각각 DDR 몇이지?",
        "램 사기 전에 보드 지원 세대하고 메모리 표기 적고 맞는지 알려 줘.",
        "보드쪽이랑 메모리쪽 DDR 몇임? 같은 세대 맞나?",
        "두 제품에 적힌 세대가 다르면 알려 주시고 양쪽 세대도 표시해 주세요.",
        "DDR뒤 숫자 두 개가 같은지요. 보드 것과 램 것 둘 다 짚어 줘요.",
        "지원 목록 전체 얘기 말고 세대 표기 둘을 보여주고 맞는지만 답해줘.",
    ),
}

CONTEXTS = {
    "dev": [
        "악보 출력실",
        "캠핑 장비 대여점",
        "입시 학원",
        "독립 영화제",
        "가구 모델링실",
        "택배 접수처",
    ],
    "test": [
        "공연장 음향실",
        "공유 사무실",
        "독서실 데스크",
        "대학 실습실",
        "촬영 스튜디오",
        "동호회 대회장",
    ],
}
PRODUCTS = {
    "dev": ["멀티탭", "패드 컨트롤러", "추가 송신기", "외부 튜너", "단자 보호캡", "클립형 조명"],
    "test": [
        "오디오 인터페이스",
        "화상 카메라",
        "수직 거치대",
        "카드 어댑터",
        "캡처 장치",
        "입력 전환기",
    ],
}


def scenario(topic, split, boards, i):
    purpose = CONTEXTS[split][i % 6]
    product = PRODUCTS[split][(i + i // 6) % 6]
    alt = PRODUCTS[split][(i + i // 6 + 1 + i // 12) % 6]
    m = i + (50 if split == "dev" else 1)
    amount = 1200000 + 17310 * m
    delta = 19700 + 110 * m
    cap = 95 + m * 3
    gap = (1, 0, 2, 19, 3, 10, 8)[i % 7]
    count = 4 + m
    day = ["금요일", "월요일", "수요일", "목요일", "화요일", "토요일"][(i + i // 6) % 6]
    raw = topic in ("quote", "cart", "balance", "performance", "clearance") and i % 2 == 0
    mode = "raw" if raw else "grounded"
    project = [
        "신규 좌석 마련",
        "공동 구매",
        "설비 교체",
        "기기 증설",
        "예비 장비 준비",
        "단기 행사",
        "노후 장치 교체",
    ][i // 6]
    first = f"{purpose}에서 {project} 중이에요. 전에는 다른 쪽으로도 얘기했어요."
    for side in range(2):
        sign = 1 if side else -1
        if topic == "quote":
            e = dict(before=amount, delta=sign * delta)
            note = f"{product} 항목은 이번에 {'넣는' if side else '빼는'} 거예요."
            info = f"종전 총비용 {amount:,}원. {product} {delta:,}원 {'신규 반영' if side else '취소'}."
            if not raw:
                info += f" 최종 청구액 {amount + sign * delta:,}원."
        elif topic == "cart":
            unit = 8900 + m * 70
            q = 1 + (i % 5) + side
            budget = amount + (q - side) * unit + (0 if i % 3 == 0 else unit // 2)
            e = dict(before=amount, unit=unit, qty=q, budget=budget)
            note = f"그냥 {product} 수량을 최종 {q}개로 해줘요. 원래 견적에 더해요."
            info = (
                f"한도 {budget:,}원. 기본 {amount:,}원에 개당 {unit:,}원짜리 {product} {q}개 추가."
            )
            if not raw:
                total = amount + q * unit
                info += f" 합산액 {total:,}원. " + (
                    f"초과 {total - budget:,}원" if total > budget else f"잔여 {budget - total:,}원"
                )
        elif topic == "balance":
            spent = cap - (gap if side else -max(gap, 1))
            e = dict(limit=cap, spent=spent)
            note = "남아 있는 항목만 봐 줘요. 잠깐 얘기한 추가분은 취소했어요."
            info = f"확정 총비용 {spent}만 원, 지출 상한 {cap}만 원."
            if not raw:
                info += f" {'잔여' if spent <= cap else '초과'} {abs(cap - spent)}만 원."
        elif topic in ("stock", "delivery"):
            have = count + i % 3 if side else 0 if i % 5 == 0 else count - (1 + i % 3)
            e = dict(have=have, need=count)
            note = f"신청 인원이 바뀌어 최종 수량은 {count}개예요."
            info = f"{product} 요청분 {count}개, 재고 {have}개. 전량 {'가능' if side else '불가'}. 입고일 모름."
            if topic == "delivery":
                e["day"] = day if i % 2 else None
                info += (
                    " 출고 예정일 " + day if e["day"] else " 발송 자료 없음"
                ) + ". 수령일 미확정."
        elif topic == "dispatch":
            e = dict(day=day if side else None)
            note = "다음 모임에 쓰려면 수요일까지는 받아야 해요. 늦으면 곤란해요."
            info = f"{product} 수령 날짜 정보 없음. " + (
                f"발송은 {day} 예정." if side else "출고 일정 등록 전."
            )
        elif topic == "performance":
            res = ["4K", "FHD", "QHD"]
            measured = res[i % 3]
            asked = res[(i + side) % 3]
            e = dict(asked=asked, measured=measured, fps=80 + m)
            note = f"아까 건 취소요. 마지막으로 {asked} 해상도를 쓸 겁니다."
            info = f"가상 게임 테스트. 평균 {80 + m} FPS는 {measured} 기록 한 건뿐."
            if not raw:
                info += f" {asked} 기록 " + ("없음" if side else "있음")
        elif topic == "reuse":
            e = dict(keep=[product], buy=[alt]) if side else dict(keep=[product, alt], buy=[])
            note = f"아까 주문 얘긴 접고 {product} 그대로 쓸래요. {alt} 쪽은 " + (
                "새로 사요." if side else "안 바꿔요."
            )
            info = f"최종 목록 / {product} 유지 / {alt} " + ("신규 구입" if side else "유지")
        elif topic == "standard":
            doc = boards[i % len(boards)] if i % 3 else None
            b = doc["board"] if doc else 4 + (i % 2)
            ram = b if side else 9 - b
            e = dict(board=b, ram=ram)
            note = f"메모리에 적힌 게 DDR{ram}네요. 그걸로요."
            model = doc["model"] if doc else f"시험용 메인보드 {m}"
            if doc:
                e["chunk"] = doc["chunk"]
            info = f"{model} 지원 DDR{b}. 보유 모듈 DDR{ram}. 세대 {'일치' if side else '불일치'}. 실제 키트 동작 미확인."
        elif topic == "clearance":
            limit = 135 + m if i % 2 else 249 + m
            size = limit - (gap if side else -max(1, gap))
            e = dict(limit=limit, size=size)
            note = f"도면에서 {limit + 3}으로 봤는데 정정할게요. 공간 상한은 {limit}mm입니다."
            info = f"{'공랭 쿨러 높이' if i % 2 else '그래픽카드 길이'} {size}mm / 허용 {limit}mm."
            if not raw:
                info += " 통과" if side else " 초과"
        elif topic == "correction":
            chosen = cap if side else cap + 7
            e = dict(amount=chosen, old=cap + 7 if side else cap)
            note = f"{e['old']}만 원 건은 폐기하고 {chosen}만 원으로 서명했어요."
            info = f"효력 있는 한도 {chosen}만 원. {e['old']}만 원은 무효."
        elif topic == "needs":
            e = dict(budget=cap if side else None)
            note = f"금액 상한은 {cap}만 원이에요." if side else "아직 얼마 쓸지 결정하지 못했어요."
            info = (
                "확정 금액 " + str(cap) + "만 원" if side else "한도 미입력"
            ) + ". 화면 구매 범위 공란."
        else:
            raise ValueError(topic)
        yield (
            [
                first,
                "지금 적용할 조건을 말씀해 주세요.",
                note,
                "마지막 말씀을 기준으로 확인할게요.",
            ],
            f"{purpose} {project}. " + info,
            e,
            mode,
        )


def cases(split, boards):
    rows = []
    for k in TOPICS:
        for i in range(PAIRS[split]):
            purpose = CONTEXTS[split][i % 6]
            question = purpose + " 건인데요. " + ASK[k][i // 6 + 1 if split == "test" else 0]
            pair = f"v9-{split}-{k}-{i:02}"
            for side, (history, info, e, mode) in enumerate(scenario(k, split, boards, i)):
                row = dict(
                    id=f"{pair}-{side}",
                    pair=pair,
                    source="synthetic",
                    topic=k,
                    style="holdout",
                    mode=mode,
                    history=history,
                    question=question,
                    facts=info,
                    expected=e,
                )
                if "chunk" in e:
                    row["evidence_id"] = e["chunk"]
                rows.append(row)
    random.Random(90817).shuffle(rows)
    return rows
