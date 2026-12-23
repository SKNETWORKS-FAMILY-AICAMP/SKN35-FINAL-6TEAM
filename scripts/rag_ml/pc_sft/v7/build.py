"""가상 상담을 재현한다. 운영 데이터와 기존 모델의 출력은 읽지 않는다."""

import argparse
import json
import random
import re
import unicodedata
from collections import Counter
from pathlib import Path

from cases import evaluation

HERE = Path(__file__).resolve().parent
SEED = "buildwise-pc-v7-1"
PARTS = [
    "파워",
    "케이스",
    "그래픽카드",
    "메모리",
    "SSD",
    "메인보드",
    "프로세서",
    "공랭쿨러",
    "모니터",
    "키보드",
    "마우스",
    "저장장치",
]
USES = [
    "온라인 강의 녹화",
    "쇼핑몰 사진 보정",
    "4K 영상 컷 편집",
    "라이브 방송",
    "건축 도면 작업",
    "3D 캐릭터 모델링",
    "인디 게임 개발",
    "문서 작성",
    "회계 업무",
    "게임 방송 송출",
    "웹 개발",
    "음악 녹음",
    "일러스트 작업",
    "가상 머신 실습",
    "대용량 엑셀 작업",
    "FPS 게임",
    "레이싱 게임",
    "영상 자막 작업",
    "통계 분석",
    "모바일 앱 개발",
    "영상 회의",
    "게임용 서버 운영",
    "여행 사진 정리",
    "영화 감상",
    "인터넷 강의 수강",
    "게임 플레이 녹화",
    "웹툰 채색",
    "머신러닝 실습",
    "쇼츠 제작",
    "코딩 공부",
    "디지털 드로잉",
    "시뮬레이션 게임",
]


def suffix(word, pair):
    final = (ord(word[-1]) - ord("가")) % 28 if "가" <= word[-1] <= "힣" else 0
    return word + pair[0 if final else 1]


def topic(word):
    return suffix(word, "은는")


def subject(word):
    return suffix(word, "이가")


def obj(word):
    return suffix(word, "을를")


def sample(question, facts, answer, history=None):
    data = {"question": question, "facts": facts, "answer": answer}
    if history:
        data["history"] = list(history)
    return data


def reuse(r):
    a, b = r.sample(PARTS, 2)
    if {a, b} == {"SSD", "저장장치"}:
        b = "케이스"
    action = r.randrange(3)
    first = f"{suffix(a, '과와')} {b}"
    intro = r.choice(
        [
            f"{first} 말인데요.",
            f"견적에 있는 {a}, {b} 있잖아.",
            f"아까 얘기한 {first},",
            f"{a} 쪽이랑 {b} 쪽은요.",
            f"견적 다시 보니까 {first} 있던데요.",
        ]
    )
    if action == 0:
        fact = f"계속 사용할 부품 두 가지는 {a}, {b}. 추가 구매 없음."
        answer = r.choice(
            [
                f"{topic(first)} 둘 다 기존 제품을 그대로 쓰시면 돼요.",
                f"{a}도 {b}도 재사용하기로 했어요. 따로 주문하실 필요가 없어요.",
                f"기존 {first} 모두 유지하는 조건이에요.",
                f"두 부품 다 재사용해요. {first} 모두 구매 목록에서 빠져 있어요.",
            ]
        )
    elif action == 1:
        fact = f"최종 교체 대상 {a}, {b}. 두 부품 모두 새로 구매."
        answer = r.choice(
            [
                f"{first} 모두 새로 구매하는 조건이에요.",
                f"{a}도 {b}도 새 제품으로 바꾸기로 하셨어요.",
                f"{first} 두 가지 모두 교체하는 견적이에요.",
            ]
        )
    else:
        fact = (
            f"보유품 유지 {a}. 구매할 부품 {b}."
            if r.randrange(2)
            else f"신규 구매는 {b} 한 가지. {topic(a)} 재사용."
        )
        answer = r.choice(
            [
                f"{topic(a)} 그대로 쓰고 {b}만 새로 구매하기로 했어요.",
                f"지금 쓰시는 {obj(a)} 유지해요. {topic(b)} 새 제품으로 바꾸는 조건이에요.",
                f"구매할 건 {b} 하나예요. {topic(a)} 재사용하시면 돼요.",
            ]
        )
    q = r.choice(
        [
            "둘 다 사기로 했었나요?",
            "기존 거 쓰는 게 있었지?",
            "최종적으로 어떻게 하기로 했어?",
            "뭘 다시 주문해야 해요?",
            "집에 있는 걸 또 살까 봐요. 확인 부탁해요.",
            "새로 사는 건 어느 쪽이죠?",
            "재사용 여부만 정리해 줘.",
        ]
    )
    history = None
    if r.randrange(2):
        history = (
            f"{first} 둘 다 바꾸는 안도 비교하고 싶어.",
            "비교용 구성과 최종 선택을 나눠서 볼게요.",
        )
    return sample(f"{intro} {q}", fact, answer, history)


def stock(r):
    part = r.choice(
        [
            "케이스 팬",
            "메모리 모듈",
            "저소음 팬",
            "무선 마우스",
            "키보드",
            "유선 헤드셋",
            "외장 SSD",
            "랜 케이블",
            "분배기",
            "모니터 암",
            "팬 허브",
            "USB 허브",
            "먼지 필터",
            "케이블 타이 세트",
            "방열판",
            "충전기",
            "영상 케이블",
            "웹캠",
            "무선 어댑터",
            "마우스 패드",
        ]
    )
    need = r.randint(2, 12)
    have = r.choice([0, need, r.randint(1, need - 1), need + r.randint(1, 7)])
    label = r.choice(
        [
            "전시용",
            "회의실용",
            "직원용",
            "교육장용",
            "사무실용",
            "동아리용",
            "매장용",
            "연습실용",
            "공용",
            "예비용",
        ]
    )
    request = r.choice(
        [
            f"{part} {need}개가 필요한데",
            f"{obj(part)} {need}개 주문하려고요.",
            f"{part} 수량을 {need}개로 바꿀게요.",
            f"이번에 {part} {need}개 사려는데",
        ]
    )
    q = r.choice(
        [
            "재고가 충분한가요?",
            "전부 살 수 있어?",
            "한 번에 주문 가능한지 궁금해요.",
            "수량이 모자라진 않을까요?",
            "지금 몇 개 있죠?",
            "재고만 확인해 줘.",
        ]
    )
    fact = f"{part} 현재 판매 가능 수량 {have}개. 요청 {need}개. 입고 일정 미정."
    if have == 0:
        answer = r.choice(
            [
                f"{topic(part)} 현재 품절이라 {need}개를 바로 구매하실 수 없어요.",
                f"지금은 {part} 재고가 없어요. 다음 입고 일정도 아직 정해지지 않았어요.",
                f"남아 있는 {subject(part)} 없어 요청하신 수량을 준비하기 어려워요.",
            ]
        )
    elif have < need:
        answer = r.choice(
            [
                f"{part} 재고가 {have}개라서 {need}개를 모두 구매하실 수 없어요. {need - have}개가 부족해요.",
                f"현재 {have}개만 남아 있어요. 요청하신 {need}개보다 {need - have}개 모자라요.",
                f"지금 구매 가능한 {topic(part)} {have}개예요. {need}개를 맞추려면 {need - have}개가 더 필요해요.",
            ]
        )
    else:
        answer = r.choice(
            [
                f"현재 재고가 {have}개라 요청하신 {need}개 모두 구매 가능해요.",
                f"{part} {have}개가 남아 있어요. {need}개를 한 번에 주문하실 수 있어요.",
                f"필요하신 {need}개를 모두 살 수 있어요. 현재 {part} 재고는 {have}개예요.",
            ]
        )
    if r.randrange(3) == 0:
        return sample(
            f"{request} {q}",
            fact,
            answer,
            (
                f"{label} {part} {need + 1}개를 생각 중이에요.",
                "필요하신 수량이 확정되면 알려 주세요.",
            ),
        )
    return sample(f"{label}으로 {request} {q}", fact, answer)


def clearance(r):
    part, measure, low, high = r.choice(
        [
            ("공랭 쿨러", "높이", 115, 180),
            ("그래픽카드", "길이", 220, 390),
            ("파워", "길이", 130, 195),
            ("케이스", "폭", 170, 250),
            ("CPU 쿨러", "높이", 75, 165),
            ("본체", "높이", 320, 560),
            ("그래픽카드", "두께", 38, 80),
            ("모니터", "가로 폭", 480, 900),
            ("라디에이터", "길이", 250, 410),
            ("키보드", "가로 폭", 300, 490),
            ("스피커", "높이", 150, 315),
            ("미니 PC", "너비", 110, 220),
        ]
    )
    limit = r.randint(low, high)
    gap = r.choice([0, -1, 1, -r.randint(2, 24), r.randint(2, 24)])
    size = limit - gap
    q = r.choice(
        [
            f"{part} {subject(measure)} {size}mm래요.",
            f"{part} 사려는데 {measure} 제한이 {limit}mm래요.",
            f"{size}mm짜리 {part},",
            f"{part} {measure} 다시 재니까 {size}mm야.",
            f"제한이 {limit}mm인 곳에 {part} 설치하려고요.",
            f"이 {part} 실측 {topic(measure)} {size}mm예요.",
        ]
    )
    end = r.choice(
        [
            "규격상 들어갈까요?",
            "공간이 얼마나 남을까?",
            "안 맞으면 미리 알려 줘.",
            "몇 mm 차이예요?",
            "크기 때문에 바꿔야 하나요?",
            "제한 안에 들어오는지 확인해 주세요.",
            "치수가 아슬아슬한데 괜찮아?",
            "한쪽 치수만 먼저 봐주세요.",
        ]
    )
    fact = f"{part} {measure} {size}mm. 허용 상한 {limit}mm 이하. 다른 설치 조건 미확인."
    if gap < 0:
        answer = r.choice(
            [
                f"{subject(measure)} {size}mm로 허용치 {limit}mm를 {-gap}mm 초과해 설치할 수 없어요.",
                f"최대 {limit}mm까지 들어가는데 {part} {topic(measure)} {size}mm예요. {-gap}mm 커서 들어가지 않아요.",
                f"{topic(part)} {size}mm라 제한인 {limit}mm보다 {-gap}mm 더 커요. 이 공간에는 맞지 않아요.",
            ]
        )
    elif gap > 0:
        answer = r.choice(
            [
                f"{topic(measure)} {size}mm로 상한 {limit}mm 안에 들어가요. {gap}mm 여유가 있어요.",
                f"최대 {limit}mm까지 허용되고 {topic(part)} {size}mm라 {measure} 기준으로는 {gap}mm 남아요.",
                f"{part} {subject(measure)} {size}mm여서 {limit}mm 제한을 충족해요. 여유는 {gap}mm예요.",
            ]
        )
    else:
        answer = r.choice(
            [
                f"{part} {subject(measure)} {size}mm로 허용치와 같아요. 이 치수는 맞지만 여유가 없어요.",
                f"최대치와 실측값이 모두 {size}mm예요. {measure} 기준은 충족하지만 추가 공간은 없어요.",
                f"{size}mm로 한도에 딱 맞아요. 여유가 없어 다른 간섭도 확인해 주세요.",
            ]
        )
    history = (
        (
            f"{part} 치수는 일단 {size + 5}mm로 봐 주세요.",
            "실측한 값이 나오면 다시 비교해 드릴게요.",
        )
        if "다시 재니까" in q
        else None
    )
    return sample(q + " " + end, fact, answer, history)


def balance(r):
    item = r.choice(
        [
            "조립비",
            "배송비",
            "운영체제 비용",
            "모니터 값",
            "본체 가격",
            "저장장치 추가 비용",
            "그래픽카드 교체비",
            "설치비",
            "메모리 증설 비용",
            "마우스 가격",
            "백업 비용",
            "키보드 값",
            "쿨러 비용",
            "주변 기기 값",
            "추가 보증료",
            "케이스 가격",
        ]
    )
    total = r.randint(85, 365)
    cost = r.randint(1, 24)
    delta = r.choice([0, r.randint(1, 54), -r.randint(1, cost), r.randint(1, 25)])
    before = total - cost - delta
    spent = before + cost
    request = r.choice(
        [
            f"{item} {cost}만 원도 넣으면",
            f"견적에 {item}까지 추가할게요.",
            f"예산은 {total}만 원인데 {item}도 내야 해요.",
            f"지금 금액에 {obj(item)} 합쳐 봐 줘.",
            f"{topic(item)} 따로였지? 그것까지 내면",
        ]
    )
    end = r.choice(
        [
            "최종 금액이랑 차액 알려 줘.",
            "총 얼마고 얼마나 남아요?",
            "예산 안에서 해결돼?",
            "추가로 준비할 돈이 있을까요?",
            "다 합쳐서 계산해 줄래요?",
            "한도 넘는지 체크 부탁해요.",
        ]
    )
    facts = f"한도 {total}만 원. 기존 소계 {before}만 원. 별도 {item} {cost}만 원. 반영한 합계 {spent}만 원."
    if delta > 0:
        answer = r.choice(
            [
                f"{item}까지 총 {spent}만 원이에요. 예산에서 {delta}만 원 남아요.",
                f"합계는 {spent}만 원이고 {delta}만 원 여유가 있어요.",
                f"모두 더하면 {spent}만 원이라 한도보다 {delta}만 원 적어요.",
            ]
        )
    elif delta < 0:
        answer = r.choice(
            [
                f"총 {spent}만 원으로 한도를 {-delta}만 원 초과해요.",
                f"{obj(item)} 포함하면 {spent}만 원이에요. 예산보다 {-delta}만 원 더 필요해요.",
                f"합계가 {spent}만 원이라 {-delta}만 원이 부족해요.",
            ]
        )
    else:
        answer = r.choice(
            [
                f"모두 합치면 {spent}만 원으로 예산에 딱 맞아요. 남는 금액은 없어요.",
                f"총액은 {spent}만 원이에요. 한도와 같아서 추가 부담도 잔액도 없어요.",
            ]
        )
    history = (
        (f"예산은 {total}만 원으로 잡아 주세요.", f"현재 소계는 {before}만 원이에요.")
        if r.randrange(2)
        else None
    )
    return sample(request + " " + end, facts, answer, history)


def needs(r):
    use = r.choice(USES)
    amount = r.randint(85, 330)
    opening = r.choice(
        [
            f"{use} 때문에 컴퓨터를 바꾸려고요.",
            f"{use} 위주로 쓸 건데요.",
            f"처음 조립해요. {use} 중심으로 쓸게요.",
            f"집에서 {use} 할 PC가 필요해.",
            f"소음 적은 컴퓨터로 {use} 하고 싶어요.",
            f"{use} 할 때 쓰는 PC 좀 봐주세요.",
        ]
    )
    request = r.choice(
        [
            "어떤 것부터 골라야 하죠?",
            "가성비로 한 대 추천해 줘.",
            "견적 받을 수 있어요?",
            "뭐가 좋을까요?",
            "한 대 맞춰 주세요.",
            "처음이라 뭘 알려 드려야 하는지 모르겠어요.",
        ]
    )
    if r.randrange(2):
        return sample(
            opening + " " + request,
            f"주 용도 {use}. 본체 예산 미확인.",
            r.choice(
                [
                    f"{use}에 맞춰 부품을 추려 볼게요. 본체 예산은 얼마까지 생각하세요?",
                    f"{use}에 쓸 본체에 얼마까지 쓰실 수 있을까요?",
                    f"{use} 위주로 구성할 때 기준이 될 예산을 알려 주세요.",
                    f"먼저 본체에 쓰실 금액을 알려 주시겠어요? 그 범위에서 {use}에 맞는 구성을 살펴볼게요.",
                    f"{use}에 필요한 성능과 비용을 함께 볼게요. 예산 상한은 어느 정도인가요?",
                ]
            ),
        )
    facts = f"주 용도 {use}. 총예산 {amount}만 원. 모니터 포함 여부 미정."
    return sample(
        opening + " " + request,
        facts,
        r.choice(
            [
                f"{use}용으로 총 {amount}만 원 안에서 볼게요. 모니터도 같이 구매하실까요?",
                f"{amount}만 원에 모니터 값도 포함할까요? 그래야 {use}용 본체에 쓸 금액을 정할 수 있어요.",
                f"{use} 위주로 맞춰 볼게요. {amount}만 원을 본체에만 쓰실지 모니터까지 넣을지 알려 주세요.",
            ]
        ),
        (f"다 합쳐서 {amount}만 원까지 쓸게요.", "어떤 작업에 쓰실 예정인가요?"),
    )


def dispatch(r):
    part = r.choice(
        [
            "조립 PC",
            "키보드",
            "스피커",
            "게임용 본체",
            "노트북",
            "무선 마우스",
            "영상 편집용 PC",
            "모니터",
            "쿨러",
            "그래픽카드",
            "파워",
            "휴대용 모니터",
            "케이스",
            "저장장치",
            "메모리",
            "외장 SSD",
            "미니 PC",
        ]
    )
    day = r.choice(["월요일", "화요일", "수요일", "목요일", "금요일", "토요일"])
    intro = r.choice(
        [
            f"이번에 고른 {part} 말이에요.",
            f"{part} 주문 화면을 보고 있는데요.",
            f"아까 상담한 {part},",
            f"장바구니에 담았던 {part} 건이에요.",
            f"{part} 배송 때문에 물어봐요.",
        ]
    )
    if r.randrange(3) == 0:
        q = r.choice(
            [
                "접수는 된 거야?",
                "결제까지 끝난 거 맞죠?",
                "이대로 주문된 건지 궁금해요.",
                "이제 기다리기만 하면 되나요?",
                "결제됐다고 보면 되지?",
            ]
        )
        if r.randrange(2):
            return sample(
                intro + " " + q,
                f"{part} 견적 검토 단계. 접수 및 결제 내역 없음.",
                r.choice(
                    [
                        f"{topic(part)} 견적만 검토 중이에요. 주문 접수와 결제 모두 진행되지 않았어요.",
                        f"아직 {part} 주문이 접수되지 않았고 결제 내역도 없어요.",
                    ]
                ),
            )
        return sample(
            intro + " " + q,
            f"{part} 주문 접수 기록 있음. 결제 대기.",
            r.choice(
                [
                    f"{part} 주문은 접수됐어요. 결제는 아직 대기 중이에요.",
                    f"접수는 끝났지만 {part} 결제는 아직 완료되지 않았어요.",
                ]
            ),
        )
    q = r.choice(
        [
            f"{day}에 꼭 받아야 해요. 가능할까요?",
            f"{day} 도착 확실하죠?",
            "언제 출고되는지 확답 좀 주세요.",
            "배송 날짜 잡혔나요?",
            "발송이랑 도착일 둘 다 확인될까요?",
            "급해서 그러는데 도착 보장돼?",
            "출고 예정일이 도착하는 날인가요?",
        ]
    )
    if r.randrange(2):
        return sample(
            intro + " " + q,
            f"{part} 출고일 미정. 도착 보장 자료 없음.",
            r.choice(
                [
                    f"{part} 출고 일정이 아직 정해지지 않아 도착일을 보장할 수 없어요.",
                    f"{topic(part)} 아직 출고일이 미정이에요. 도착 날짜도 확답드리기 어려워요.",
                    f"출고일이 확인되지 않아 {part} 배송일도 확정할 수 없어요.",
                ]
            ),
        )
    return sample(
        intro + " " + q,
        f"{part} {day} 출고 예정. 도착일 미정.",
        r.choice(
            [
                f"{topic(part)} {day} 출고 예정이에요. 실제 도착 날짜는 아직 알 수 없어요.",
                f"{day}은 발송 예정일이에요. {part} 도착일은 보장할 수 없어요.",
                f"{part} 발송은 {day}로 예정돼 있지만 도착일은 미정이에요.",
            ]
        ),
    )


def correction(r):
    part = r.choice(
        [
            "본체",
            "모니터",
            "그래픽카드",
            "주변 기기",
            "키보드",
            "헤드셋",
            "저장장치",
            "스피커",
            "노트북",
            "메모리",
            "냉각 장치",
            "케이스",
            "파워",
            "마우스",
            "메인보드",
            "프로세서",
            "백업 장치",
            "미니 PC",
        ]
    )
    original = (
        r.randint(4, 18) if part in ("키보드", "마우스", "헤드셋", "스피커") else r.randint(10, 95)
    )
    changed = original + r.randint(1, min(30, original))
    history = (
        f"{topic(part)} {original}만 원까지만 쓸게요.",
        f"{part} 예산을 {original}만 원으로 잡을게요.",
    )
    confirm = r.randrange(2)
    change = (
        r.choice(
            [
                f"생각이 바뀌었어. {changed}만 원으로 올릴게.",
                f"한도를 {changed}만 원으로 확정할게요.",
                f"아까보다 더 써도 돼요. {changed}만 원까지요.",
            ]
        )
        if confirm
        else r.choice(
            [
                f"{changed}만 원짜리도 비교만 해 봤잖아요.",
                f"만약 {changed}만 원이면 어떨지도 궁금한 거예요.",
                f"{changed}만 원은 가정일 뿐이에요.",
            ]
        )
    )
    q = r.choice(
        [
            f"실제 {part} 예산은 얼마로 잡혀 있죠?",
            f"{part} 쪽에 얼마까지 쓰기로 했지?",
            f"{part} 한도만 다시 말해 줘.",
            f"그럼 {part} 예산을 얼마로 보면 될까요?",
            f"최종 {part} 상한을 확인해 주세요.",
        ]
    )
    if confirm:
        return sample(
            change + " " + q,
            f"{part} 한도를 {original}만 원에서 {changed}만 원으로 변경 확정.",
            r.choice(
                [
                    f"최종 {part} 예산은 {changed}만 원이에요.",
                    f"수정하신 대로 {topic(part)} {changed}만 원까지로 볼게요.",
                    f"{part} 한도는 {changed}만 원으로 바뀌었어요.",
                ]
            ),
            history,
        )
    return sample(
        change + " " + q,
        f"{part} 확정 한도 {original}만 원. {changed}만 원은 비교용.",
        r.choice(
            [
                f"확정된 {part} 예산은 여전히 {original}만 원이에요.",
                f"{topic(part)} {original}만 원까지예요. {changed}만 원은 비교만 한 금액이에요.",
                f"{part} 한도는 말씀하신 {original}만 원 그대로예요.",
            ]
        ),
        history,
    )


def standard(r):
    host, part, kind, options = r.choice(
        [
            ("메인보드", "메모리", "메모리 규격", ("DDR4", "DDR5")),
            ("노트북", "램", "메모리 규격", ("DDR4", "DDR5")),
            ("보드", "CPU", "소켓", ("가형", "나형", "다형")),
            ("케이스", "메인보드", "보드 규격", ("ATX", "ITX")),
            ("본체", "파워", "전원공급장치 규격", ("ATX", "SFX")),
            ("쿨러", "브래킷", "체결 규격", ("소형", "대형")),
            ("모니터", "영상 케이블", "단자", ("HDMI", "DP")),
            ("노트북", "충전 케이블", "커넥터", ("가형", "나형")),
            ("팬 허브", "냉각 팬", "커넥터", ("3핀", "4핀")),
            ("외장 케이스", "SSD", "지원 규격", ("가형", "나형")),
            ("그래픽카드", "모니터", "영상 단자", ("HDMI", "DP")),
            ("미니 PC", "저장장치", "슬롯 규격", ("가형", "나형")),
        ]
    )
    a, b = r.sample(options, 2)
    if r.randrange(2):
        b = a
    intro = r.choice(
        [
            f"{host} 쪽과 {part} 쪽을 같이 봐주세요.",
            f"{part} 주문 직전인데 {host} 쪽이 걸려요.",
            f"{host} 그대로 두고 {part}만 바꾸려고요.",
            f"{host} 하나랑 {part} 하나를 골랐는데",
            f"예전에 쓰던 {part} 있잖아요. {host} 쪽하고 함께 봐주세요.",
        ]
    )
    q = r.choice(
        [
            "규격이 맞는지 봐 줘.",
            "둘이 바로 연결될까요?",
            f"{kind} 문제는 없을까요?",
            "안 맞으면 어느 쪽을 바꿔야 하죠?",
            "이 조합 그대로 가능해요?",
            "서로 호환되는지 확인 부탁해요.",
            "규격 검사 결과가 궁금해요.",
            "그냥 써도 돼요?",
        ]
    )
    facts = f"가상 {kind} 검사. {topic(host)} {a} 전용. {topic(part)} {b}. 같은 규격만 직접 연결 가능. 다른 조건 미확인."
    if a == b:
        answer = r.choice(
            [
                f"{host} 쪽과 {part} 쪽이 모두 {a} 규격이라 {kind} 기준은 맞아요.",
                f"두 제품 모두 {a} 규격을 써요. {topic(kind)} 일치하고 다른 설치 조건은 추가 확인이 필요해요.",
                f"{part} 규격도 {a}여서 {host} 쪽과 {subject(kind)} 같아요.",
                f"{topic(host)} {a} 규격을 지원해요. {topic(part)} 같은 {a} 규격이라 이 조건을 충족해요.",
            ]
        )
    else:
        answer = r.choice(
            [
                f"{topic(host)} {a} 전용이고 {topic(part)} {b} 규격이라 직접 연결할 수 없어요.",
                f"{a} 전용 {host}에 {b} 규격은 맞지 않아요. {topic(part)} {a} 규격으로 골라 주세요.",
                f"{host} 쪽은 {a}, {part} 쪽은 {b} 규격이에요. {subject(kind)} 달라 그대로는 사용할 수 없어요.",
                f"{a} 전용인 {topic(host)} {b} 규격을 지원하지 않아요. {part} 선택을 다시 보셔야 해요.",
            ]
        )
    return sample(intro + " " + q, facts, answer)


def performance(r):
    game = r.choice(
        [
            "신작 RPG",
            "레이싱 게임",
            "온라인 슈팅 게임",
            "농장 게임",
            "스포츠 게임",
            "전략 게임",
            "오픈월드 게임",
            "비행 시뮬레이터",
            "격투 게임",
            "생존 게임",
            "협동 게임",
            "샌드박스 게임",
            "리듬 게임",
            "축구 게임",
            "농구 게임",
            "액션 게임",
            "공포 게임",
            "퍼즐 게임",
            "건설 게임",
            "팀 대전 게임",
        ]
    )
    measured, wanted = r.sample(("FHD", "QHD", "4K"), 2)
    fps = r.randint(55, 178)
    preset = r.choice(["높음", "중간", "낮음", "매우 높음"])
    q = r.choice(
        [
            f"{game} {wanted}에서 몇 프레임쯤 나와요?",
            f"{wanted}로 {game} 하면 끊김 없을까?",
            f"{game} 할 때 {wanted}에서도 {r.choice([60, 120, 144])}프레임 나오죠?",
            f"{game} 프레임 알려 줘. 해상도는 {wanted}야.",
            f"{wanted}에서 {game} 돌려 본 결과 있어요?",
            f"{obj(game)} {wanted}에서 할 때 평균 FPS가 궁금해요.",
            f"그 견적으로 {game}도 {wanted}에서 쾌적할까요?",
        ]
    )
    if r.randrange(2):
        measured = wanted
    fact = f"가상 {game} 테스트. {measured}에서 {preset} 설정으로만 측정. 평균 {fps}fps. 최저 프레임 미측정."
    if wanted == measured:
        answer = r.choice(
            [
                f"{wanted} {preset} 설정에서 평균 {fps}fps였어요. 최저 프레임은 확인되지 않았어요.",
                f"{game} 실측값은 {wanted} {preset} 설정에서 평균 {fps}프레임이에요. 항상 이 수치가 유지된다고 보장할 수는 없어요.",
            ]
        )
    else:
        answer = r.choice(
            [
                f"{measured}에서만 측정해 {wanted} 성능은 확인할 수 없어요.",
                f"{game} 테스트는 {measured} {preset} 설정에서만 진행했어요. {wanted} 프레임은 별도 측정이 필요해요.",
                f"{wanted} 실측값은 아직 없어요. {measured} 결과만으로 끊김이 없다고 보장하기 어려워요.",
            ]
        )
    return sample(q, fact, answer)


def quote(r):
    part = r.choice(
        [
            "조립비",
            "모니터",
            "키보드",
            "마우스",
            "외장 SSD",
            "스피커",
            "무선 공유기",
            "추가 팬",
            "운영체제",
            "웹캠",
            "모니터 암",
            "헤드셋",
            "저장장치",
            "배송비",
            "설치비",
            "마우스 패드",
            "USB 허브",
            "메모리 추가분",
            "추가 보증",
            "블루투스 어댑터",
            "스탠드",
            "외장 케이스",
        ]
    )
    old = r.randint(820, 3050) * 1000
    amount = r.randint(15, 280) * 1000
    add = r.randrange(2)
    new = old + amount if add else old - amount
    action = "추가" if add else "제외"
    first = (
        r.choice(
            [
                f"{part}도 넣어 주세요.",
                f"{part} 가격도 같이 내려고 해요.",
                f"빠뜨린 {part}도 추가할래요.",
            ]
        )
        if add
        else r.choice(
            [
                f"{topic(part)} 빼 주세요.",
                f"이번엔 {part} 없이 갈게요.",
                f"{part} 항목은 제외합시다.",
            ]
        )
    )
    last = r.choice(
        [
            "수정된 금액은요?",
            "총 얼마예요?",
            "다시 합산해 줄래?",
            "그럼 제가 내야 할 금액이 어떻게 되나요?",
            "얼마로 바뀌는 거야?",
            "최종 견적만 부탁합니다.",
        ]
    )
    fact = f"변경 전 {old:,}원. {part} {amount:,}원 {action}. 나머지 비용 동일. 변경 후 {new:,}원."
    answer = r.choice(
        [
            f"{obj(part)} {action}한 최종 견적은 {new:,}원이에요.",
            f"{part} {amount:,}원을 {action}하면 총 {new:,}원이에요.",
            f"{part} 항목을 {action}해서 {new:,}원으로 바뀌어요.",
        ]
    )
    return sample(
        first + " " + last,
        fact,
        answer,
        (f"{part} 항목을 바꾸기 전 금액부터 알려 줘.", f"지금 합계는 {old:,}원이에요."),
    )


TOPICS = (
    reuse,
    stock,
    clearance,
    balance,
    needs,
    dispatch,
    correction,
    standard,
    performance,
    quote,
)


def key(text):
    return re.sub(r"[\W_\d]", "", unicodedata.normalize("NFKC", text).casefold())


def training():
    for make in TOPICS:
        rng = random.Random(SEED + make.__name__)
        questions = set()
        answers = Counter()
        for _ in range(20000):
            row = make(rng)
            q = key(row["question"])
            if q in questions or answers[row["answer"]] >= 4:
                continue
            questions.add(q)
            answers[row["answer"]] += 1
            yield {**row, "topic": make.__name__}
            if len(questions) == 300:
                break
        else:
            raise ValueError(f"{make.__name__} 유형의 고유 예제 부족 {len(questions)}")


def rows(split):
    records = list(training() if split == "train" else evaluation(split))
    random.Random(SEED + split).shuffle(records)
    return [
        {"id": f"v7-{split}-{i:04d}", "source": "synthetic", **row}
        for i, row in enumerate(records, 1)
    ]


def load(path):
    return [json.loads(line) for line in path.read_text("utf8").splitlines()]


def validate(data):
    used = {key(row["question"]) for s in data for row in load(HERE.parent / f"{s}.jsonl")}
    previous_facts = set()
    for split, items in data.items():
        current_facts = {key(r["facts"]) for r in items}
        if previous_facts & current_facts:
            raise ValueError("다른 분할과 확인 내용 중복")
        previous_facts.update(current_facts)
        topics = Counter(row["topic"] for row in items)
        if topics != {make.__name__: 300 if split == "train" else 12 for make in TOPICS}:
            raise ValueError("유형별 수량 오류")
        questions = set()
        histories = set()
        pairs = {}
        for row in items:
            if (
                not row["facts"].strip()
                or not row["question"].strip()
                or row["source"] != "synthetic"
            ):
                raise ValueError("입력 누락")
            if "history" in row and (len(row["history"]) != 2 or not all(row["history"])):
                raise ValueError("대화 이력 오류")
            if "history" in row:
                histories.add(key(row["history"][0]))
            q = key(row["question"])
            if q in used or (split == "train" and q in questions):
                raise ValueError(f"질문 중복 {row['id']} {q}")
            questions.add(q)
            if split == "train":
                if "expected" in row or not row["answer"].strip():
                    raise ValueError("학습 정답 오류")
            else:
                if "answer" in row:
                    raise ValueError("정답 노출")
                pairs.setdefault(row["pair"], []).append(row)
        for pair, values in pairs.items():
            a, b = values
            if (
                a["facts"] == b["facts"]
                or a["expected"] == b["expected"]
                or a["question"] != b["question"]
                or a.get("history") != b.get("history")
            ):
                raise ValueError(f"대조 문항 오류 {pair}")
        if split != "train" and len(questions) != len(pairs):
            raise ValueError("서로 다른 쌍의 질문 중복")
        if histories & used:
            raise ValueError("이력의 고객 질문이 다른 분할에 포함됨")
        used.update(questions | histories)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="없을 때만 새로 생성")
    args = parser.parse_args()
    data = {s: rows(s) for s in ("train", "dev", "test")}
    validate(data)
    for split, items in data.items():
        path = HERE / f"{split}.jsonl"
        content = "".join(
            json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in items
        )
        if args.write and not path.exists():
            with path.open("x", encoding="utf8", newline="\n") as f:
                f.write(content)
        if path.read_text("utf8") != content:
            raise ValueError(f"재현 불일치 {path.name}")
        print(split, len(items), "이력 포함", sum("history" in r for r in items))
    print("고유 답변", len({r["answer"] for r in data["train"]}))


if __name__ == "__main__":
    main()
