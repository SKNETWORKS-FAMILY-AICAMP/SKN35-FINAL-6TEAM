"""Fictional store training conversations. Product facts and balances come from each fixture."""

from decimal import Decimal


def synthetic_rows():
    labels = ("산들", "바위", "보리", "달빛", "차곡", "새결", "마루", "연못")
    roles = (
        ("desk", "책상"),
        ("table", "식탁"),
        ("chair", "의자"),
        ("wardrobe", "옷장"),
        ("sofa", "소파"),
        ("bed", "침대"),
    )
    keep = ("낮은 책꽂이", "접이식 벤치", "전신거울", "이동식 카트", "벽걸이 시계", "작은 화분대")
    for i in range(48):
        role, noun = roles[i % 6]
        group = f"training-store-{i + 1:02d}"
        name = f"{labels[i // 6]} {noun}"
        owned = keep[(i // 2 + i % 3) % len(keep)]
        price = 63500 + 2300 * i + 100 * (i % 5)
        budget = ((price // 10000) + 3 + (i % 6)) * 10000
        new_budget = budget + 30000 if i % 3 == 0 else ((price // 10000) - 1) * 10000
        width, depth = 850 + 10 * (i % 9), 510 + 10 * (i % 7)
        room = [2900 + 100 * (i % 6), 3600 + 100 * (i % 4)]
        size = f"{room[0] / 1000:g}m × {room[1] / 1000:g}m"
        color = ("회색", "하얀색", "밤색")[i % 3]
        stock = dict(
            name=name,
            sku=f"TRAIN-{i + 1}",
            price=price,
            width_mm=width,
            depth_mm=depth,
            color=color,
            source_url=None,
        )
        history = []

        def gaps(b, cost=price):
            return f"{b - cost:,}원이 남아요." if b >= cost else f"{cost - b:,}원이 부족해요."

        first = [
            f"{size} 방을 꾸미는데 {owned}는 두고 {noun}을 사려 해요. {budget:,}원 안에서 매장 제품을 골라 주세요.",
            f"이미 {owned}가 있는 {size} 공간이에요. {budget:,}원으로 {noun}을 산다면 품명과 값은요?",
            f"{noun} 구입비가 {budget:,}원이고 쓰던 {owned}는 남길 거예요. 방은 {size}인데 판매 중인 모델을 짚어 주세요.",
            f"이번에 채울 건 {noun}이고 원래 있던 {owned}는 계속 써요. {size} 방에 두려고 하는데 {budget:,}원 안에서 후보와 가격을 말해 주세요.",
        ][(i // 3) % 4]
        turns = [(first, f"{name}이 {price:,}원이라 예산 안이에요.", budget, True, False)]
        family = (i // 6 + i % 6) % 6
        if family in (0, 3):
            turns.extend(
                [
                    (
                        [
                            "앞서 고른 상품 한 개를 결제한 뒤 남겨 둘 수 있는 금액은요?",
                            "지출 한도에서 그 모델값을 제외한 나머지만 원으로 말해 주세요.",
                        ][i % 2],
                        gaps(budget),
                        budget,
                        True,
                        True,
                    ),
                    (
                        f"총액 한도를 {new_budget:,}원으로 수정해요. 방금 상품을 그대로 담으면 차이가 어떻게 돼요?",
                        gaps(new_budget),
                        new_budget,
                        True,
                        True,
                    ),
                    (
                        "지금 장만하는 것과 예전부터 쓰는 것을 구별해서 들려주세요.",
                        f"이번에 살 가구는 {noun}이고, 원래 쓰던 {owned}는 그대로 두세요.",
                        new_budget,
                        False,
                        True,
                    ),
                ]
            )
        elif family in (1, 4):
            turns.extend(
                [
                    (
                        "그 가구는 바닥에 닿는 두 변이 어떻게 돼요?",
                        f"{name}은 폭 {width}mm, 깊이 {depth}mm예요.",
                        budget,
                        True,
                        True,
                    ),
                    (
                        "그러면 집 문을 열었을 때 전혀 걸리지 않겠죠? 여는 방향은 아직 안 쟀어요.",
                        "지금은 단정하기 어려워요. 문이 열리는 방향과 가구를 놓을 자리까지의 간격을 재 주세요.",
                        budget,
                        False,
                        True,
                    ),
                    (
                        f"방은 그대로고 제가 쓸 수 있는 돈만 {new_budget:,}원이에요. 제 방 크기와 바뀐 금액을 같이 확인해 주세요.",
                        f"방은 {size}이고 현재 예산은 {new_budget:,}원이에요.",
                        new_budget,
                        False,
                        True,
                    ),
                ]
            )
        else:
            changed = keep[(keep.index(owned) + 1) % len(keep)]
            turns.extend(
                [
                    (
                        "그 금액에 기사님 방문 비용이 포함돼 있는지까지 알 수 있어요?",
                        f"{price:,}원은 상품 대금이에요. 방문 비용은 매장에 별도로 확인해야 해요.",
                        budget,
                        True,
                        True,
                    ),
                    (
                        f"사용 중인 물건을 잘못 말했네요. {owned} 대신 {changed}를 계속 사용해요. 기존 가구가 뭔지 확인해 줘요.",
                        f"기존에 계속 쓰실 가구는 {changed}예요.",
                        budget,
                        False,
                        True,
                    ),
                    (
                        "처음 추천한 제품 이름과 물건값을 지불하고 남는 금액을 한 문장으로 부탁해요.",
                        f"{name}을 사시면 {budget - price:,}원이 남아요.",
                        budget,
                        True,
                        True,
                    ),
                ]
            )
        for n, (q, a, b, has_catalog, depends) in enumerate(turns, 1):
            conditions = {
                "requirements": {"active": True, "room_mm": room},
                "basket": {
                    "active": True,
                    "budget": b,
                    "categories": [role],
                    "pending_constraint": False,
                },
            }
            facts = {"changed_conditions": {}}
            if has_catalog:
                facts["catalog"] = {
                    "items": {role: stock},
                    "subtotal_krw": price,
                    "remaining_krw": b - price,
                    "missing": [],
                    "delivery_and_installation_included": False,
                    "bed_price_is_frame_only": role == "bed",
                    "price_basis": "가상 판매점 카탈로그",
                }
                assert Decimal(b) - Decimal(price) == facts["catalog"]["remaining_krw"]
            yield dict(
                id=f"{group}-{n}",
                group=group,
                source="synthetic",
                target_source="synthetic_verified",
                question=q,
                history=list(history),
                answer=a,
                server=facts,
                conditions=conditions,
                documents=[],
                room_budget=False,
                depends_on_history=depends,
            )
            history.extend([dict(role="user", content=q), dict(role="assistant", content=a)])
