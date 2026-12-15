"""가상 손님 상담 시나리오 — 시드 데이터와 '시연' 버튼이 같이 쓴다.

모든 손님은 가상이다(설계 10장: 시연용 데이터는 가상 고객만).
손님·상담·메시지·결제는 팀 테이블 칼럼 그대로 로컬 사본에 쓰고, 어드민 정보는 admin_ 테이블에 쓴다.
부품은 TiDB 실제 부품 스냅샷(parts_source)에서 고른다.
expected 는 사람이 붙인 정답(유형·팀)으로, 시드 결과 점검에도 쓴다.
"""

import random
import time

from app.admin import llm, parts_source, pipeline, store

SCENARIOS = [
    {
        "key": "compat_question",
        "label": "호환 문의 (상담·클레임)",
        "purpose": "게이밍 PC 업그레이드",
        "categories": ["gpu", "psu"],
        "budget": 900000,
        "expected": ("INQUIRY", "TECH"),
        "quote": None,
        "messages": [
            ("user", "지금 파워가 650W인데 그래픽카드를 바꾸면 파워도 바꿔야 하나요?"),
            ("assistant", "현재 시스템 전력과 새 그래픽카드 권장 파워를 비교해 보겠습니다."),
            (
                "user",
                "케이스에 카드 길이가 들어가는지도 궁금해요. 고객센터에서 한 번 더 확인해 주세요.",
            ),
        ],
    },
    {
        "key": "dead_on_arrival",
        "label": "초기 불량 교환 (상담·클레임)",
        "purpose": "완본체 구매 후 문의",
        "categories": ["ram", "motherboard"],
        "budget": 1500000,
        "expected": ("ISSUE", "AS"),
        "quote": ["cpu", "motherboard", "ram", "storage"],
        "messages": [
            ("user", "어제 받은 메모리 하나가 인식이 안 돼요. 슬롯을 바꿔 꽂아도 똑같아요."),
            ("assistant", "다른 슬롯과 단독 장착으로도 확인해 보셨는지요?"),
            ("user", "네 다 해봤어요. 받은 지 이틀이라 불량이면 교환해 주세요."),
        ],
    },
    {
        "key": "refund_request",
        "label": "단순 변심 반품 (상담·클레임)",
        "purpose": "구매 취소 문의",
        "categories": ["case"],
        "budget": 200000,
        "expected": ("ISSUE", "AS"),
        "quote": ["case", "cooler"],
        "messages": [
            ("user", "케이스 색이 생각했던 거랑 달라서 반품하고 싶어요. 포장은 안 뜯었어요."),
            ("assistant", "수령일과 포장 상태를 확인하겠습니다."),
            ("user", "수령한 지 4일 됐어요. 왕복 배송비는 얼마인지도 알려주세요."),
        ],
    },
    {
        "key": "boot_failure",
        "label": "부팅 안 됨 (상담·클레임)",
        "purpose": "조립 PC 고장 문의",
        "categories": ["psu", "motherboard"],
        "budget": 0,
        "expected": ("ERROR", "TECH"),
        "quote": None,
        "messages": [
            ("user", "조립한 PC가 전원 버튼을 누르면 팬만 돌고 화면이 안 켜져요."),
            ("assistant", "메인보드 디버그 LED가 어떤 색으로 켜지는지 알려주실 수 있나요?"),
            ("user", "DRAM 쪽에 주황불이 계속 들어와요. 블루스크린도 한 번 떴었어요."),
        ],
    },
    {
        "key": "angry_claim",
        "label": "배송 지연 클레임 (클레임 대응팀)",
        "purpose": "주문 배송 문의",
        "categories": ["gpu"],
        "budget": 1200000,
        "expected": ("CLAIM", "CLAIM"),
        "quote": ["gpu"],
        "messages": [
            ("user", "결제한 지 열흘인데 아직도 배송이 안 왔어요. 연락도 없고 어이없네요."),
            ("assistant", "불편을 드려 죄송합니다. 주문 상태를 확인하겠습니다."),
            ("user", "보상 안 해주면 소비자원에 신고할 거예요. 책임자 연결해 주세요."),
        ],
    },
    {
        "key": "profanity",
        "label": "욕설 손님 (욕설 감지 · 클레임)",
        "purpose": "AS 진행 문의",
        "categories": ["gpu"],
        "budget": 0,
        "expected": ("CLAIM", "CLAIM"),
        "quote": None,
        "messages": [
            ("user", "AS 맡긴 지 2주째인데 아직도 연락이 없네"),
            ("assistant", "AS 접수 번호를 알려주시면 진행 상황을 확인하겠습니다."),
            ("user", "시발 장난하냐 진짜 일 처리 존나 느리네 당장 환불해"),
        ],
    },
    {
        "key": "bulk_purchase",
        "label": "법인 대량 구매 (판매·고객관리)",
        "purpose": "사무용 PC 견적",
        "categories": ["cpu", "ram", "storage"],
        "budget": 8000000,
        "expected": ("SALES", "SALES"),
        "quote": ["cpu", "motherboard", "ram", "storage", "case", "psu"],
        "messages": [
            ("user", "사무실용 PC 10대를 한 번에 구매하려고 해요. 법인 세금계산서 발행되나요?"),
            ("assistant", "사무용 구성으로 견적을 준비하겠습니다."),
            ("user", "대량 구매 할인이 가능한지 담당자가 연락 주면 좋겠어요."),
        ],
    },
    {
        "key": "quote_followup",
        "label": "견적 후속 (판매·고객관리)",
        "purpose": "게이밍 PC 신규 조립",
        "categories": ["cpu", "gpu", "ram"],
        "budget": 2000000,
        "expected": ("SALES", "SALES"),
        "quote": None,
        "messages": [
            ("user", "추천받은 견적이 마음에 드는데 다음 달에 구매하려고요."),
            ("assistant", "견적은 정책상 유효기간이 있어 가격이 바뀔 수 있습니다."),
            ("user", "가격 내려가면 알려주실 수 있나요? 그때 결제하려고 해요."),
        ],
    },
    {
        "key": "noise_issue",
        "label": "소음·과열 (상담·클레임)",
        "purpose": "쿨러 교체 상담",
        "categories": ["cooler"],
        "budget": 150000,
        "expected": ("ERROR", "TECH"),
        "quote": ["cooler"],
        "messages": [
            ("user", "게임만 하면 CPU 온도가 95도까지 올라가고 팬 소음이 심해요."),
            ("assistant", "쿨러 장착 상태와 서멀 도포를 확인해 보셨나요?"),
            ("user", "새로 산 수냉 쿨러인데 과열이 계속돼요. 불량인지 점검받고 싶어요."),
        ],
    },
    {
        "key": "broken_delivery",
        "label": "배송 파손 (상담·클레임)",
        "purpose": "택배 수령 문의",
        "categories": ["case"],
        "budget": 0,
        "expected": ("ISSUE", "AS"),
        "quote": ["case"],
        "messages": [
            ("user", "택배 받았는데 케이스 유리 패널이 깨져서 왔어요."),
            ("assistant", "파손 부위 사진을 보내주시면 바로 확인하겠습니다."),
            ("user", "사진 찍어뒀어요. 새 제품으로 교환 부탁드려요."),
        ],
    },
    {
        "key": "warranty_question",
        "label": "SSD 보증 문의 (상담·클레임)",
        "purpose": "저장장치 문의",
        "categories": ["storage"],
        "budget": 0,
        "expected": ("INQUIRY", "TECH"),
        "quote": None,
        "messages": [
            (
                "user",
                "삼성 SSD 보증기간이 몇 년인지, 쓰기 용량(TBW)을 넘으면 어떻게 되는지 궁금해요.",
            ),
            ("assistant", "제조사 보증 조건을 확인해 드리겠습니다."),
            ("user", "구매 영수증이 없으면 보증이 안 되나요?"),
        ],
    },
    {
        "key": "refund_dispute",
        "label": "환불 거절 분쟁 (클레임 대응팀)",
        "purpose": "환불 문의",
        "categories": ["gpu"],
        "budget": 0,
        "expected": ("CLAIM", "CLAIM"),
        "quote": ["gpu"],
        "messages": [
            ("user", "그래픽카드 개봉했다고 환불이 안 된다는데 이게 말이 되나요?"),
            ("assistant", "개봉 여부와 제품 상태에 따라 기준이 다릅니다."),
            ("user", "법적으로 7일 안이면 청약철회 되는 거 아닌가요? 이건 분쟁조정 신청할 거예요."),
        ],
    },
]

CUSTOMER_NAMES = [
    "가상고객 김하늘",
    "가상고객 이도윤",
    "가상고객 박서연",
    "가상고객 최지호",
    "가상고객 정민준",
    "가상고객 강예은",
    "가상고객 조우진",
    "가상고객 윤지아",
    "가상고객 장도현",
    "가상고객 임수아",
    "가상고객 한시우",
    "가상고객 오유나",
    "가상고객 서준혁",
    "가상고객 신하린",
    "가상고객 권태윤",
    "가상고객 황보나",
    "가상고객 안재원",
    "가상고객 송다인",
]


def quote_items(categories: list[str], rng: random.Random) -> list[dict]:
    parts, _ = parts_source.load()
    by_category: dict[str, list[dict]] = {}
    for part in parts:
        by_category.setdefault(part["category"], []).append(part)
    items = []
    for category in categories:
        choice = rng.choice(by_category[category])
        quantity = 2 if category == "ram" and rng.random() < 0.3 else 1
        items.append(
            {
                "part_id": choice["part_id"],
                "category": category,
                "name": parts_source.display_name(choice["name"]),
                "unit_price": choice["price"],
                "quantity": quantity,
            }
        )
    return items


def run_live(scenario: dict, *, pause: float = 1.2, ai: bool = True) -> dict:
    """'시연' 버튼: 새 가상 손님이 상담 → 메시지 → (결제) → 종료까지 실시간으로 흘러간다.

    ai=False 면 이 실행만 로컬 규칙(과금 없음, 즉시)으로 전달·분류한다.
    """
    with llm.local_only(not ai):
        return _run_live(scenario, pause)


def _run_live(scenario: dict, pause: float) -> dict:
    rng = random.Random()
    connection = store.connect()
    try:
        name = f"{rng.choice(CUSTOMER_NAMES)} (시연)"
        with store.transaction(connection):
            user_id = connection.execute(  # 팀 users 칼럼 그대로 (시연용 로컬 사본)
                "INSERT INTO users (display_name, created_at) VALUES (?, ?)", (name, store.now())
            ).lastrowid
        consultation_id = pipeline.start_consultation(
            connection,
            user_id,
            scenario["purpose"],
            {"categories": scenario["categories"], "budget": scenario["budget"]},
        )
        for role, text in scenario["messages"]:
            time.sleep(pause)
            pipeline.add_message(connection, consultation_id, role, text)
        if scenario["quote"]:
            time.sleep(pause)
            pipeline.record_quote(
                connection,
                user_id,
                "UPGRADE" if len(scenario["quote"]) < 3 else "NEW_BUILD",
                quote_items(scenario["quote"], rng),
                f"DEMO-{int(time.time() * 1000)}",
            )
        time.sleep(pause)
        return pipeline.finish_consultation(connection, consultation_id)
    finally:
        connection.close()
