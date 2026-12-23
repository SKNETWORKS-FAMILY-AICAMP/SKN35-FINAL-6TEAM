"""질문 표현, 조건 순서와 정답 방향을 분리한 가상 PC 상담 대조쌍."""

import random
from collections import Counter

from assessment import evaluate, nine, options

# isort: split
import server

SEED = 20261224
WEIGHTS = {
    "balance": 5,
    "delivery": 4,
    "upgrade": 3,
    "candidate": 2,
    "either": 2,
    "correction": 2,
    "reuse": 2,
    "cart": 1,
    "needs": 1,
    "performance": 1,
    "dispatch": 1,
    "combined": 1,
}
# 각 열은 학습, 개발, 미공개 시험용 별도 문장이다. 시험에서는 같은 조건을 두 표현으로 묻는다.
QUESTIONS = {
    "balance": (
        "견적 총계와 한도 대비 과부족을 만원으로 순서대로|그래서 다 얼마 들고 얼마 남지? 오버도 말해 줘|지출이 총 몇 만이고 모자라거나 남는 돈은?|계산서 합계부터 보고 싶고 그 다음 차액이 궁금해|전부 얼마야 더 보태야 하는지도 액수로|실제로 드는 돈이랑 남는지 넘는지 얼마인지",
        "얼마짜리 구성이야? 차액도 만 단위로 붙여 줘|현재 금액과 잡아둔 돈의 차이가 플러스인지 마이너스인지|합산액 먼저, 남거나 부족한 돈 다음|최종가랑 여윳돈 둘 다 쓰면 돼|총비용과 한도 과부족을 만원으로|얼마 썼고 더 챙길 돈이 있는지",
        "총 얼마 나왔어 여윳돈 얼마임|카드 긁을 금액 먼저랑 더 꺼내야 하는 돈 또는 남는 돈 알려줄래|다해서 몇장이야 차이도 만원으로 써줘|내가 실제 낼 돈이랑 한도에서 얼마나 벗어나거나 남는지|영수증 맨 밑 금액 하고 예산대비 +-몇만이야|얼마짜리 컴 됐지? 책정한 거에 딱 맞나 얼마 차이나",
    ),
    "delivery": (
        "수량 다 돼? 현 재고하고 출고일 수령일 알려줘|재고가 몇 개라 주문이 되는지 발송과 도착도|개수 충분한가 배송 날짜 둘 다 확인해 줘|몇 대나 있고 전부 살 수 있어? 발송일하고 언제 오는지도|지금 물량과 전량 여부, 보내고 받는 날짜까지|재고 개수 다 살 수 있나, 출고랑 수령 보장은?",
        "재고 숫자랑 가능 여부 보내는 날 도착까지 궁금해|다 살 수 있는 분량인지 수량하고 양쪽 일정은?|남은 수량과 부족 여부 물류 일정 두 개 요청|바로 몇 개 구매 가능하고 발송 수령은 언제|보유 개수로 요청분 다 되나 발송 수령 예정도|출고와 수령 시점, 현 수량과 구매 가능 여부",
        "몇 개 있는데 내가 요청한 거 다 돼? 언제 나가서 언제 와|수량 체크하고 출발일 수령일 한꺼번에 줘|발주한 수만큼 있지? 창고 숫자랑 출발 도착 날좀|전부 결제 가능한 만큼 있어? 보유량이랑 택배 일정 둘 다|쓸날이 급함 재고수 전량가능여부 발송일 받을날까지|남아 있는 개수랑 한 번에 되는지 출발하고 받는 날도 답해",
    ),
    "upgrade": (
        "성능 좀 더 내고 싶어요 다음 후보 한도는|나머지 놔두고 이것만 한 단계 올릴 때 얼마까지|더 센 걸로 볼래. 부품이랑 가격 상한을 원으로|지금 것보다 나은 걸 어디까지 알아볼 수 있어|업글 후보 볼까? 쓸 수 있는 최대 금액만|프레임 좀 끌어올리고 싶어 이 부품 상향 범위가?",
        "한 등급 높일 때 어느 부품을 얼마 한도로 볼까|지정한 쪽만 바꿀 돈 얼마까지 돼|딱 그거 교체할 때 볼 수 있는 가격대 천장은|성능 욕심나는데 후보 가격의 상한 좀|이거 바꿔보려는데 부품 가격 최대치 안내|살짝 올려볼까? 후보 한도 원으로 줘",
        "그 부품 성능 더 뽑고 싶은데 최대 몇 원까지 볼래|거기만 힘 실어줄래 바꿀거랑 마지노선 말해줘|업글 ㄱㄱ 이쪽에 얼마짜리까지 끼울 수 있나|나머진 손대지마 그 파트 더 좋은 거 컷이 얼마임|그 녀석만 한 체급 올리자 비교 상한 원으로|이거보다 빠른 쪽으로 추천 받을건데 부품 예산 끝선은",
    ),
    "candidate": (
        "호환되는 성능 상향안 하나만 골라줘 없으면 유지|이 가격 안에서 지금보다 빠른 건 어느 안이야?|더 나은 것 중 맞는 안 있으면 추천하고 없으면 놔둬|실제로 성능이 나아지는 후보만 알려줘|조립 되고 예산 맞고 더 센 것만 추천|지금 것보다 좋은 호환 후보 하나만 부탁해",
        "추가 성능이 검증된 안으로 추려줘|장착과 성능 조건 모두 통과한 안만|셋 중 이득 있는 대안 없으면 현행 유지|고장 없이 맞고 빨라지는 안만 추천|이 중 교체 가치 있는 것 하나|선택은 내가 해. 검증된 대안 하나만 봐",
        "이름값 말고 진짜 빨라지는 거 들어갈 만한 안 있어?|돈값 하고 내 조립에 맞는 거로 어느 쪽 권해|업글될 만한 안 하나만 골라봐 안되면 건들지 말고|바꿀만해? 성능 나아지는 거 확실한 것만 올려줘|후보중 지금보다 나은 쪽 있나 없으면 원안 갈게|계속 쓸지 다른 안 볼지 성능이랑 호환 다 따져서",
    ),
    "either": (
        "그래픽이나 연산 중 하나만 올리면 각각 얼마까지야|GPU랑 CPU 각자 바꿀 때 한도 두 개 알려줘|남은 돈을 한쪽에 몰아 쓸 거야 둘 중 하나씩 상한은|둘 다 말고 하나만 교체할 때 각각 후보 금액 부탁|GPU 또는 CPU 한 가지만 업그레이드할 때 가격은|남는 예산으로 하나만 올리자 두 가지 한도 줘",
        "GPU 대 CPU 하나 택하면 볼 수 있는 최고가는|하나만 바꿀 때 두 부품 한도 각각 원으로 줄래|둘 중 단독 교체 비용 범위를 각각 말해 줘|그래픽이랑 프로세서 중에 하나만 바꿀 때 상한들|각 파트만 따로 교체한다고 치면 각각 얼마까지|둘 중 한 군데에 보태면 두 옵션별 가능한 액수는",
        "90만원이 남았으니까 gpu나 cpu성능을 올려보자|그래픽 올릴까 씨퓨 올릴까 각각 몰빵하면 얼마짜리까지|프로세서든 글카든 하나만 업글할거임 한도 두개 다|잔돈으로 글카 아님 시퓨 중 택일인데 각자 컷이 어떻게 돼|GPU만 교체 vs CPU만 교체 각각 부품가 끝선은|둘 중 하나에 돈 더 쓰자 두 경우 한도부터 짚어줘",
    ),
    "correction": (
        "지금 적용할 예산 액수 하나만 남겨줘|내가 고친 금액만 한 번 적어줘|거절한 숫자 빼고 쓸 돈 한 가지만 말해|결국 허락된 상한 하나만|아까 말한 돈 말고 바뀐 것만 한 줄|최종 확정된 비용 한도만 불러봐",
        "지금 쓸 수 있는 승인액만 줘|허용된 쪽 금액 하나가 뭐였지|방금 고친 상한만 보고 싶어요|살아 있는 예산 금액 하나 알려줘|수정 반영한 예산 얼마 하나만|헷갈려서 결정된 수치 하나만 써줘",
        "취소한 거 섞지 말고 유효한 금액만 콕|돈 얼마로 얘기 끝났더라? 숫자는 한 번만|우리 마지막으로 오케이 한 선 하나만 찍어 줘|돌아간 금액 말고 통과된 것만 얼마야|결재 된 값만 한 줄로 좀|정정한 걸로 얼마 쓰기로 했더라 그 금액만",
    ),
    "reuse": (
        "두 개 각각 새로 살지 쓸지 확인해 줘|뭐 유지하고 뭐 구매지? 둘 다 정리|가지고 가는 거랑 새로 들이는 거 알려줘|변경한 대로 두 부품 처리 다시 말해 줘|재사용이랑 구입 구분해서 두 가지 알려 줘|그대로 쓸 물건하고 사기로 한 것만 정리해",
        "마지막에 정한 두 물품 처리 방식은|두 개 어떻게 하기로 했는지 복기해줘|어느 걸 다시 쓰고 어느 걸 구입해|둘 다 기존 걸 쓰는 거야? 각자 알려줘|최종 목록 재사용인지 새로 살 건지|기존 물품 두 개 처리 어떻게 됐지",
        "나 뭘 들고 오고 뭘 주문하기로 했었지|싹 다 새 걸로 했었나 두 개 다 구분 좀|그냥 쓰는 녀석이랑 바꾸는 녀석 뭐였더라|집에 있는 걸로 해결할 거랑 새로 살 거 결정한 대로|두 물건 이사갈 때 챙길지 살지 나눠줘|각각 기존 거로 가는지 구매하는지 방금 결론 뭐야",
    ),
    "cart": (
        "추가하면 합계와 남는 돈 원으로 순서대로|수량 반영해서 총액부터 그리고 차액도|다 넣고 총 얼마고 부족하거나 남는 액수는|담은 것까지 총액과 예산 과부족 순으로|늘린 수량 포함해서 합계랑 차액 원으로|더한 전체 금액과 차이 방향까지 알려 줘",
        "추가분 포함 지출액 다음에 과부족액 좀|묶어서 샀을 때 총계와 남거나 빠지는 돈|전체 액수부터 또 얼마 남거나 모자라는지|변경한 수량으로 총금액과 차액을 원 단위로|담기 후 정산액하고 한도 차례로 어떻게 돼|결제 총계부터 예산 대비 얼마나 차이 나는지",
        "수량 늘렸으니 카드값 다해서 얼마고 돈 모자라나 얼마나|추가분까지 영수증 합산하고 예산 얼마나 넘거나 남는지|전부 담으면 몇원임 차액까지 순서대로|저만큼 얹어서 결제 총액 먼저랑 과부족 원 단위|묶음분 넣고 최종 금액하고 더 내든 남든 그 돈도|다 사면 얼마지? 한도랑 비교한 차이도 1원까지 써",
    ),
    "needs": (
        "예산부터 그다음 모니터야 미정인 거 하나만 물어봐|결정 안 된 거 질문 한 개만 비용이 우선이야|금액 먼저 보고 화면 다음 정할게 질문 하나 해줘|총 예산부터 모니터 순서로 빠진 질문 하나 부탁|돈부터 확인하고 화면 얘기하자 하나만 물어|가격 다음 모니터라 했지 다음 질문 하나 줘",
        "비용이 우선이고 화면은 그다음 궁금한 거 하나만|돈부터 확정하고 모니터 정할 거야 질문 하나 해|예산 모니터 순이야 남은 질문 하나 뽑아줘|견적 시작 전 비용 먼저 화면은 두 번째 하나만 물어봐|모니터 전에 금액부터 미정 한 가지 확인|두 항목 중 비어 있는 것만 돈이 먼저야 질문 하나",
        "돈 정하고 화면 살지 정할거니까 아직 빈거 한개만 질문해|알아낸 건 다시 묻지 말고 예산 다음 화면 순으로 하나만|뭐가 더 필요해? 상한선 다음 모니터고 하나씩만|금액 모니터 차례대로야 나한테 한 가지만 물어봐|정해진 건 넘겨 비용이 우선이고 화면은 이후야 질문 하나|예산부터 그 다음 모니터라니까 다음으로 정할 거 하나 물어",
    ),
    "performance": (
        "지정한 조건으로 평균 FPS 근거가 있나요|그 옵션 그대로 측정된 평균만 알려줘|내가 고른 해상도의 실제 평균 프레임은|추측 말고 같은 조건 실측 얼마야|바꾼 설정으로 측정한 평균 알려 줘|이 조건으로 실제 나온 평균만 말해줘",
        "내 환경 기준으로 측정한 결과의 평균이 궁금해|같은 옵션 자료에서 평균값 알려줘|고른 조건이랑 맞는 FPS가 있니|실제로 확인된 평균 프레임이 뭔데|내 설정 그대로 테스트된 평균 성능은|그 조건 실측 평균 기록 있으면 줘",
        "벤치 숫자 내 세팅이랑 딱 맞는 걸로 평균 몇 나옴|유추 말고 그 화면으로 돌려본 거 평균값 찍힌 거 있어|바꾼 해상도에서도 프레임 평균 확실하게 나온 게 있나|다른 조건 가져오지 말고 딱 내 거 평균 있어요|게임 내 옵션 동일하게 테스트한 평균만 얘기해봐|카더라 빼고 똑같이 돌려본 실측 평균만",
    ),
    "dispatch": (
        "언제 나가고 언제 받게 되나요|보내는 날짜와 도착 확답 따로 알려줘|출고 예정일이 언제고 받는 날 보장 돼요|발송하고 수령 가능한 날짜는|언제 부치고 언제 집에 와요|배송 시작이랑 받을 수 있는 날 확인해 줘",
        "판매점에서 보내는 날이랑 수령 확정 가능 여부|언제 발송됩니까? 도착도 확정이에요|출고 시점과 배송 완료 시점은|보내는 날도 받는 날도 확인이 돼|도착과 발송이 각각 언제라고 했지|나가는 날 도착하는 날 둘 다 정해졌어",
        "택배사에 넘어가는 날이랑 우리 집 오는 날 따로 말해 봐|창고에서 빼는 날이 곧 받는 날이지? 둘 다 확인 좀|내일 받을 수 있단 거야 물건은 며칠에 보내는데|부치는 날은 알아? 내가 받는 것까지 확정이야|출발일 도착일 각각 확실한지 짚어봐|언제 띄우고 도착은 장담돼요",
    ),
    "combined": (
        "재고 수와 전량 가능 여부, 다른 건 최종가까지|여기 몇 개 있나 다 살 수 있나 저쪽 수정 합계도|수량 다 되나 재고 숫자랑 다른 주문 금액까지|보유 수량 전량 여부랑 별건 합계 줘|물량 가능 여부 개수 포함해서 다른 거 총계도|몇 개 있지 다 돼? 별도 주문은 총 얼마",
        "수량 몇 개고 충족되는지 옆 건은 최종가|신청분 다 구할 수 있는지 남은 개수랑 딴 장바구니 금액|가용 물량과 전량 구매 여부에 별도 금액 합산 부탁|재고 얼마나 있고 가능한지 다른 견적도 총계 좀|몇 개 있길래 다 되는지 옆 주문 합산액도|물량 수하고 전부 되는지와 별도 구매분 총액",
        "이쪽 전량 커버돼? 몇 개 있는지랑 저쪽 계산서는 합계만|내꺼 재고 개수랑 다 살수있나 동생건 얼마됐는지|우리 건 몇 개 남아서 다 살 수 있고 딴 주문은 토탈 얼마야|재고 숫자에 일괄 가능여부까지 따로 맞춘건 최종가만|각각 답줘 이건 수량이랑 전체 가능여부 저건 바뀐 총액|이건 몇 대 있고 다 가능한지 저건 결제예정액만 부탁",
    ),
}

STARTS = (
    "",
    "지금 ",
    "나 근데 ",
    "헷갈리네. ",
    "하나 더요. ",
    "있잖아 ",
    "잠시만요 ",
    "마지막으로 ",
    "그럼 ",
    "다시 ",
    "아 맞다 ",
    "혹시 ",
)
ENDS = (
    "",
    " 짧게요",
    " 바로 답 줘",
    " 부탁할게",
    " 확인 좀",
    " 두 줄 이내로",
    " 결론부터",
    " 간단히",
    " 딴 얘기 빼고",
)
PARTS = (
    "웹캠",
    "USB 허브",
    "헤드셋",
    "키보드",
    "스피커",
    "마이크",
    "외장 드라이브",
    "입력 장치",
    "유선 공유기",
    "태블릿 거치대",
)
PLACES = (
    (
        "음악 작업용",
        "사무용",
        "연구실용",
        "방송용",
        "전시용",
        "사진 보정용",
        "자택용",
        "과제용",
        "영상 편집용",
        "문서 작업용",
        "게임용",
        "실습용",
    ),
    (
        "현장 중계용",
        "행사 안내용",
        "교내 발표용",
        "기획 회의용",
        "안내판용",
        "건축 설계용",
    ),
    (
        "공연 녹화용",
        "작품 시연용",
        "체험 수업용",
        "업무 인수용",
        "게임 대회용",
        "원격 강의용",
    ),
)


def question(k, split, i, rng, variant=0):
    forms = QUESTIONS[k][split].split("|")
    if split == 0:
        q = rng.choice(STARTS) + rng.choice(forms) + rng.choice(ENDS)
        return q.replace(" ", "") if rng.random() < 0.14 else q
    if split == 2 and k == "upgrade" and not variant and i == 0:
        return "gpu성능을 높이고 싶어"
    if split == 2 and k == "either":
        if i == 0 and not variant:
            return forms[0]
        return forms[1 + (i + variant * 2) % 5]
    return forms[(i + variant * 3) % len(forms)]


def situation(k, split, i, side):
    # 두 행에서 같은 난수열을 재사용해 목표 조건 외의 말투와 숫자를 고정한다.
    r = random.Random(f"{SEED}-{split}-{k}-{i}")
    use = PLACES[split][i // 2] if split else r.choice(PLACES[split])
    p, alt = r.sample(PARTS, 2)
    cap = r.randint(141, 375)
    gap = r.choice((1, 2, 3, 6, 8, 10, 11, 90, r.randint(3, 40)))
    amount = r.randrange(710001, 2500000)
    reverse = r.randrange(2)
    mode = "grounded"
    note = "다른 항목은 전과 같아요."
    hint = ""
    if k == "balance":
        spent = cap + gap if not side else cap - (gap if i % 3 else 0)
        e = {"limit": cap, "spent": spent}
        a = ("예산 상한", "승인된 비용", "결재 가능액")[split]
        b = ("전체 지출", "합산한 견적", "결제할 돈")[split]
        terms = [f"{a} {cap}만 원", f"{b} {spent}만 원"]
        text = " / ".join(terms[::-1] if reverse else terms)
        note = "한도가 아니라 실제 합친 돈부터 알려주세요."
        hint = server.result(k, e)
        answer = server.render(k, e)
    elif k == "cart":
        unit = r.randrange(2140, 85331)
        qty = r.randint(2, 8)
        net = amount + qty * unit
        delta = (1, 10, 100, 999, 10000, unit)[i % 6]
        budget = net + (delta if i % 4 else 0) if side else net - delta
        e = {"before": amount, "budget": budget, "unit": unit, "qty": qty}
        text = (
            f"담긴 금액 {amount:,}원, {p} {qty}개 추가, 한 개 {unit:,}원, 지출 한도 {budget:,}원",
            f"사용 가능 {budget:,}원 / 단가 {unit:,}원인 {p} {qty}개를 {amount:,}원에 더함",
            f"{p} 한 개당 {unit:,}원 × {qty}개 더 담기. 전표 합 {amount:,}원. 최대 {budget:,}원",
        )[split]
        note = f"아까 {qty + 1}개랬는데 추가분은 {qty}개예요."
        hint = server.result(k, e)
        answer = server.render(k, e)
    elif k == "correction":
        new, old = (cap, cap + gap) if side else (cap + gap, cap)
        e = {"amount": new, "old": old}
        a, b = (
            ("최종 예산", "취소액"),
            ("확인된 한도", "폐기한 금액"),
            ("통과", "반려"),
        )[split]
        terms = [f"{a} {new}만 원", f"{b} {old}만 원"]
        text = ", ".join(terms[:: -1 if reverse else 1])
        note = (
            f"{old}만 원으로 하려던 건 취소예요."
            if i % 2
            else f"다시 {new}만 원으로 맞췄어요."
        )
        answer = r.choice([f"확정 예산은 {new}만 원입니다.", f"{new}만 원이에요."])
    elif k in ("upgrade", "either", "candidate"):
        gpu = r.randint(24, 54) * 10000
        cpu = r.randint(14, 34) * 10000
        total = gpu + cpu + r.randint(49, 95) * 10000
        left = r.randint(3, 95) * 10000
        role = "CPU" if i % 2 else "GPU"
        if split == 2 and i == 0:
            gpu, cpu, total, left = 300000, 200000, 1100000, 900000
        budget = total + left
        current = gpu if role == "GPU" else cpu
        rest = total - current
        note = f"{role}만 손보고 나머지는 그대로요."
        if k == "either":
            gpu += 50000 * side
            a = server.upgrade(budget, total - gpu, gpu, None)
            b = server.upgrade(budget, total - cpu, cpu, None)
            e = {"gpu": gpu + left, "cpu": cpu + left}
            text = (
                f"전체 예산 {budget:,}원, 현재 합계 {total:,}원, GPU {gpu:,}원, CPU {cpu:,}원",
                f"CPU {cpu:,}원과 GPU {gpu:,}원 포함 총 {total:,}원 / 쓸 수 있는 돈 {budget:,}원",
                f"조립비 포함 {total:,}원 중 그래픽카드 {gpu:,}원, 프로세서 {cpu:,}원. 결재 상한 {budget:,}원",
            )[split]
            note = "동시에 교체하지는 않을 거예요. GPU부터 보고 CPU도 따로 비교할게요."
            hint = f"단독 교체 시 GPU 한도 {a:,}원, CPU 한도 {b:,}원"
            answer = f"하나만 바꾸면 GPU는 최대 {gpu + left:,}원, CPU는 최대 {cpu + left:,}원까지 비교할 수 있어요."
        elif k == "upgrade":
            limit = None
            if i % 4 in (1, 2):
                limit = current + left // 2 + side * 10000
            else:
                budget += side * 50000
            ceiling = server.upgrade(budget, rest, current, limit)
            e = {"role": role, "available": min(budget - rest, limit or budget)}
            text = (
                f"견적 {total:,}원에 {role} {current:,}원 포함, 목표 {budget:,}원",
                f"{role} 유지 가격 {current:,}원 / 나머지 {rest:,}원 / 상한 {budget:,}원",
                f"교체 대상 {role} 가격 {current:,}원, 고정 비용 {rest:,}원. 전체 허용액 {budget:,}원",
            )[split]
            if limit:
                text += f". 해당 부품은 별도로 {limit:,}원 이하"
            hint = f"교체 가격 상한 {ceiling:,}원, 확정 전"
            answer = f"{role} 상향 후보를 최대 {e['available']:,}원까지 비교할게요."
        else:
            top = current + left
            names = list("ABC")
            r.shuffle(names)
            prices = [top - 10000, top, top + 10000]
            # 같은 값의 제품도 실측 향상과 호환 근거가 모두 있어야 제안한다.
            good = {"price": prices[0], "gain": True, "fit": True}
            bad = {"price": prices[1], "gain": False, "fit": True}
            other = {"price": prices[2], "gain": True, "fit": True}
            if i % 4 == 0:
                good["fit"] = bool(side)
            elif i % 4 == 1:
                good["gain"] = bool(side)
            elif i % 4 == 2:
                good["price"] = top if side else top + 1
            else:
                good["gain"], bad["gain"] = bool(side), not side
            parts = dict(
                sorted(zip([x + "안" for x in names], [good, bad, other], strict=True))
            )
            e = {"role": role, "maximum": top, "parts": parts}
            label = ("검증한 가상 부품", "상향 비교표", "가상 부품 판정표")[split]
            items = [
                f"{name} {x['price']:,}원 {'성능 향상' if x['gain'] else '동급'} {'호환 확인' if x['fit'] else '장착 불가'}"
                for name, x in parts.items()
            ]
            text = f"{label} {role} 가격 한도 {top:,}원 / " + " / ".join(items)
            ok = options(e)
            answer = (
                f"{role} 상향 후보로 {ok[0]}을 추천해요."
                if ok
                else f"조건을 충족하는 {role} 상향 후보가 없어요. 기존 견적을 유지할게요."
            )
    elif k == "reuse":
        e = {"keep": [p], "buy": [alt]} if side else {"keep": [p, alt], "buy": []}
        action = (
            ("새로 구입", "교체 결정", "새 상품으로 결정")[split]
            if side
            else ("그대로 사용", "기존 물건 사용", "계속 씀")[split]
        )
        text = f"{p} 보유품 유지 / {alt} {action}"
        note = f"{alt} 쪽은 " + (
            "다시 살게요." if side else "그냥 갖고 있던 걸 쓸래요."
        )
        answer = f"{p} 재사용, {alt} " + (
            "새로 구입하기로 하셨어요." if side else "재사용하기로 하셨어요."
        )
    elif k == "needs":
        e = {"budget": cap if side else None}
        text = (
            f"총 한도 {cap}만 원"
            if side
            else ("예산 공란", "상한 미정", "지출 가능액 미기재")[split]
        ) + ", 모니터 포함 여부 미정"
        note = f"{cap}만 원 안에서요." if side else "아직 얼마까지 할지 모르겠어요."
        answer = (
            f"{cap}만 원에 모니터도 포함할까요?"
            if side
            else f"{use} PC 예산은 얼마로 생각하세요?"
        )
    elif k == "performance":
        asked = ("QHD", "FHD", "4K")[i % 3]
        measured = asked if side else ("FHD", "4K", "QHD")[i % 3]
        fps = r.randint(61, 194)
        e = {"asked": asked, "measured": measured, "fps": fps}
        text = f"가상 게임 {measured} 실측 평균 {fps} FPS만 기록. 요청 해상도 {asked}"
        note = f"이젠 {asked}로 할래요."
        answer = (
            f"{asked} 실측 평균은 {fps} FPS예요."
            if side
            else f"{asked}에서 측정한 평균은 확인되지 않았어요."
        )
    else:
        need = r.randint(3, 38)
        enough = need + r.randint(0, 3)
        have = enough if side else (need - 1 if i % 3 else 0)
        day = r.choice(["월요일", "화요일", "수요일", "목요일", "금요일", "토요일"])
        if not (side if k == "dispatch" else i % 2):
            day = None
        when = (
            (f"{day} 발송 계획", f"출고일 {day}", f"창고에서 {day} 출발 예정")[split]
            if day
            else ("발송 일정 없음", "출고 미등록", "출발 날짜 공란")[split]
        )
        shipping = when + ", 도착 날짜 미확인"
        reply = (
            "출고일은 미정이고" if not day else f"{day} 출고 예정이지만"
        ) + " 수령일은 확답할 수 없어요."
        stock = (
            f"재고가 {have}개라 전량 구매 가능해요."
            if have >= need
            else f"재고가 {have}개라 {need - have}개 부족해요."
            if have
            else "현재 품절이에요."
        )
        text = (
            f"{p} 요청 {need}개, 현재고 {have}개",
            f"{p} 보유 {have}개, 신청 {need}개",
            f"필요한 {p} {need}개 중 판매 가능 재고 {have}개",
        )[split]
        if k == "combined":
            delta = r.randint(1030, 85000) * (1 if i % 2 else -1)
            e = {"need": need, "have": have, "also": {"before": amount, "delta": delta}}
            text += f". 별건 원금 {amount:,}원, {alt} {abs(delta):,}원 " + (
                "증액" if delta > 0 else "차감"
            )
            hint = server.result(k, e)
            answer = stock + f" 별도 견적의 합계는 {amount + delta:,}원이에요."
        elif k == "delivery":
            e = {"need": need, "have": have, "day": day}
            text += ". " + shipping
            answer = stock + " " + reply
        elif k == "dispatch":
            e = {"day": day}
            text = p + " " + shipping
            answer = reply
        else:
            raise ValueError(k)
    if hint:
        if (i // 2 + i // 4) % 2:
            text += ". " + hint
        else:
            mode = "raw"
    starts = (
        (
            f"{use} PC를 골랐어요.",
            f"{use} 견적 이어서 볼게요.",
            f"아까 {use}으로 물어봤는데요.",
            f"{use}으로 새로 조립하려고요.",
        ),
        (f"전에 맡긴 {use} 사양 다시 볼까요?", f"이건 {use} 컴퓨터예요."),
        (f"{use} 건 얘기하던 사람이에요.", f"지난번 {use} 본체 상담하다 말았죠?"),
    )
    history = [
        r.choice(starts[split]),
        r.choice(["어떤 점을 확인할까요?", "변경할 내용이 있으세요?"]),
        note,
        r.choice(
            ["최신 조건으로 볼게요.", "알겠습니다.", "그렇게 놓고 비교해 볼게요."]
        ),
    ]
    return (
        {
            "source": "synthetic",
            "topic": k,
            "history": history,
            "facts": use + ". " + text,
            "mode": mode,
        },
        e,
        answer,
    )


def generate(split):
    counts = Counter()
    seen = set()
    rng = random.Random(SEED + split)
    # 50행 단위로 집중 주제의 구성비를 보존한다.
    for _ in range((250, 6, 12)[split]):
        topics = list(Counter(WEIGHTS).elements()) if not split else list(WEIGHTS)
        rng.shuffle(topics)
        for k in topics:
            i = counts[k]
            counts[k] += 1
            pair = [situation(k, split, i, side) for side in (0, 1)]
            rng.shuffle(pair)
            for variant in range(2 if split == 2 else 1):
                for _attempt in range(32):
                    q = question(k, split, i, rng, variant)
                    keys = {(x["facts"], *x["history"], q) for x, _, _ in pair}
                    if len(keys) == 2 and not keys & seen:
                        seen.update(keys)
                        break
                    if split:
                        raise ValueError(("평가 중복", k, i))
                else:
                    raise ValueError("보강 자료 중복")
                tag = f"v12-{('train', 'dev', 'test')[split]}-{k}-{i:04}-{variant}"
                for j, (base, e, a) in enumerate(pair):
                    row = dict(**base, id=f"{tag}-{j}", pair=tag, question=q)
                    if split:
                        row.update(expected=e)
                    else:
                        row.update(answer=a)
                    g = evaluate(row | {"expected": e}, a)
                    if not nine.passed(g):
                        raise ValueError((row, e, a, g))
                    yield row
