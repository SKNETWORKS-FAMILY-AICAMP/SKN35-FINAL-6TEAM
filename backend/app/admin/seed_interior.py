"""가구 판매점 어드민의 시연 자료 (2026-12-23).

팀 가구 도메인이 실제로 남기는 모양과 같은 칸만 쓴다.
  상담 요구  consultation_sessions.requirements = {"requirements": {...}, "basket": {...}}
             (app/contracts/interior_consult.py 의 FurnitureMemory)
  구매 확정  reference_quotes(status='CONFIRMED') → 어드민 견적 사본에 'FURNITURE' 로 담김
  상품·요청  catalog_items · purchase_requests → admin_interior_records
고객은 모두 가상이다. 팀 DB 에는 아무것도 쓰지 않는다.
"""

import random
from datetime import timedelta

from app.admin import pipeline, store

# 가구 상품(가상). sku 는 구매 품목의 상품 식별값이라 팀과 같은 자리에 둔다.
CATALOG = [
    ("BW-BED-101", "bed", "편안수면 저상형 침대 SS", "내추럴", 329_000, 7),
    ("BW-BED-102", "bed", "수납형 침대 Q", "월넛", 549_000, 3),
    ("BW-DSK-201", "desk", "집중력 책상 1200", "화이트", 189_000, 12),
    ("BW-DSK-202", "desk", "모션 데스크 1400", "블랙", 459_000, 4),
    ("BW-CHR-301", "chair", "허리편한 메쉬 의자", "그레이", 159_000, 15),
    ("BW-CHR-302", "chair", "원목 식탁 의자", "오크", 79_000, 20),
    ("BW-WRD-401", "wardrobe", "슬라이딩 옷장 1800", "아이보리", 689_000, 2),
    ("BW-SOF-501", "sofa", "3인 패브릭 소파", "베이지", 729_000, 5),
    ("BW-SOF-502", "sofa", "코지 1인 소파", "다크그린", 289_000, 9),
    ("BW-TBL-601", "table", "4인 원목 식탁", "오크", 399_000, 6),
]

# 상담 한 건: 고객이 말한 공간·예산과 고른 가구 종류. 어드민의 "고객이 말한 공간과 예산" 표가 이 말을 센다.
CASES = [
    (
        "원룸",
        "6.5",
        ("bed", "desk"),
        900_000,
        "원룸 6평인데 침대랑 책상을 같이 놓고 싶어요.",
        "zone",
    ),
    (
        "침실",
        "9.0",
        ("bed", "wardrobe"),
        1_200_000,
        "침실에 침대랑 옷장을 넣으려고 합니다.",
        "privacy",
    ),
    (
        "거실",
        "12.0",
        ("sofa", "table"),
        1_500_000,
        "거실에 소파랑 식탁 보고 있어요. 예산은 150만 원 이하로요.",
        None,
    ),
    ("서재", "5.0", ("desk", "chair"), 600_000, "공부방에 책상과 의자만 바꾸려고 해요.", "zone"),
    ("주방", "7.0", ("table", "chair"), 500_000, "주방 식탁 자리에 4인 식탁이 들어갈까요?", None),
    (
        "사무실",
        "20.0",
        ("desk", "chair"),
        3_000_000,
        "사무실에 책상 여러 개를 놓아야 합니다.",
        "zone",
    ),
    ("아이 방", "6.0", ("bed", "desk"), 800_000, "아이 방에 침대와 책상을 넣고 싶습니다.", None),
]
ANSWER = "말씀하신 공간에 맞는 구성을 추천드렸습니다. 통로 폭도 함께 확인했습니다."
BUY = [
    ("user", "추천해 주신 구성으로 구매할게요."),
    ("assistant", "구매가 확정되었습니다. 배송 일정은 문자로 안내드리겠습니다."),
]


def _memory(case) -> dict:
    """팀 가구 상담이 저장하는 요구·장바구니 모양."""
    space, pyeong, roles, budget, _, intent = case
    return {
        "requirements": {
            "active": True,
            "area_pyeong": pyeong,
            "intent": intent,
            "ceiling_drilling": False,
        },
        "basket": {"active": True, "budget": budget, "categories": list(roles), "space": space},
    }


def catalog_rows(connection, iso, when) -> int:
    """가구 상품·재고를 어드민 기록 표에 담는다(팀 catalog_items 와 같은 칸)."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS admin_interior_records(kind TEXT NOT NULL,"
        " source_id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(kind,source_id))"
    )
    with store.transaction(connection):
        for number, (sku, category, name, color, price, stock) in enumerate(CATALOG, start=1):
            connection.execute(
                "INSERT INTO admin_interior_records VALUES('catalog',?,?)"
                " ON CONFLICT(kind,source_id) DO UPDATE SET payload=excluded.payload",
                (
                    str(number),
                    store.dumps(
                        {
                            "catalog_item_id": number,
                            "sku": sku,
                            "category": category,
                            "name": name,
                            "color": color,
                            "price": float(price),
                            "stock": stock,
                            "image_url": None,
                            "specs": "{}",
                        }
                    ),
                ),
            )
    return len(CATALOG)


def build_history(connection, shop: dict, spec: dict, rng: random.Random, iso, now) -> dict:
    """가구 상담과 구매 확정을 지난 기간에 걸쳐 만든다."""
    counts = {"consultations": 0, "quotes": 0, "catalog_items": 0, "purchase_requests": 0}
    counts["catalog_items"] = catalog_rows(connection, iso, now)
    by_role: dict[str, list[tuple[int, tuple]]] = {}
    for number, row in enumerate(CATALOG, start=1):
        by_role.setdefault(row[1], []).append((number, row))
    requests = 0
    for day in range(spec["days"], -1, -1):
        for _ in range(rng.randint(*spec["daily"])):
            start = now - timedelta(days=day, hours=rng.uniform(0.5, 10))
            if start >= now - timedelta(minutes=20):
                continue
            case = rng.choice(CASES)
            user_id = rng.choice(shop["customers"])
            cid = pipeline.start_consultation(
                connection, user_id, "가구 상담", _memory(case), started_at=iso(start)
            )
            counts["consultations"] += 1
            pipeline.add_message(
                connection, cid, "user", case[4], created_at=iso(start + timedelta(minutes=1))
            )
            pipeline.add_message(
                connection, cid, "assistant", ANSWER, created_at=iso(start + timedelta(minutes=2))
            )
            bought = rng.random() < 0.62
            if bought:
                for order, (role, text) in enumerate(BUY):
                    pipeline.add_message(
                        connection,
                        cid,
                        role,
                        text,
                        created_at=iso(start + timedelta(minutes=4 + order)),
                    )
                items = [
                    {
                        "part_id": number,
                        "name": f"{row[2]} ({row[3]})",
                        "unit_price": float(row[4]),
                        "quantity": 1,
                    }
                    for role in case[2]
                    for number, row in [rng.choice(by_role[role])]
                ]
                paid = iso(start + timedelta(minutes=6))
                quote_id = pipeline.record_quote(
                    connection,
                    user_id,
                    "FURNITURE",
                    items,
                    f"BW-IN-{start:%m%d%H%M%S}-{rng.randint(10, 99)}",
                    paid_at=paid,
                    goal={"space": case[0], "budget": case[3]},
                )
                counts["quotes"] += 1
                requests += 1
                total = sum(item["unit_price"] for item in items)
                with store.transaction(connection):
                    connection.execute(
                        "INSERT INTO admin_interior_records VALUES('purchases',?,?)"
                        " ON CONFLICT(kind,source_id) DO UPDATE SET payload=excluded.payload",
                        (
                            str(requests),
                            store.dumps(
                                {
                                    "request_id": requests,
                                    "quote_id": str(quote_id),
                                    "status": "requested",
                                    "requested_at": paid,
                                    "currency": "KRW",
                                    "total_amount": total,
                                }
                            ),
                        ),
                    )
            ended = iso(start + timedelta(minutes=8 if bought else 5))
            with store.transaction(connection):
                pipeline._set_consultation_status(connection, cid, "COMPLETED", ended, ended)
    counts["purchase_requests"] = requests
    return counts
