"""화면의 설문·선택 상품과 검증 조건을 고정한다. 채점 정보는 호출 인자와 분리한다."""

import os
from collections import Counter

from app.api import interior_consult as room
from app.contracts.pc_consult import Survey
from app.domains.hardware.pc_consultation import service as pc
from app.domains.interior.consultation.layout import check_layout, parse_plan
from compare import select_cases
from full_inputs import encode
from pilot_sol import OUT

EXPANDED = os.getenv("BUILDWISE_SITE_1200") == "1"
FOUR = EXPANDED and os.getenv("BUILDWISE_FOUR") == "1"
FRESH = FOUR and os.getenv("BUILDWISE_FRESH") == "1"
PER_KIND = 100 if EXPANDED else 20
TOTAL = PER_KIND * 12
ROOT = OUT / ("site-four" if FOUR else "site-1200" if EXPANDED else "site")
if FRESH:
    ROOT = OUT / "site-fresh"
EXAM = ROOT / "cases.jsonl"
TYPES = ["info", "budget", "choice", "fit", "memory", "complex"]
SELLER = room.INTERIOR_COMPANY_ID


def survey(limit):
    return Survey(
        mode="new",
        budget=limit,
        purposes=["gaming"],
        resolution="qhd",
        frameRate="144",
        workScale="basic",
        problems=[],
        problemNote="",
        owned={},
    ).model_dump()


def catalog():
    out = {}
    for category, term in [
        ("gpu", "RTX"),
        ("cpu", "Ryzen"),
        ("motherboard", "B650"),
        ("cpu", "Ryzen 5 7600"),
        ("cpu", "Ryzen 9"),
    ]:
        out[term] = [
            {"id": r["part_id"], "name": r["name"], "price": r["current_price"]}
            for r in pc.search_parts(category, term)
        ]
    items = room.catalog._available_items(
        SELLER, ("desk", "chair"), room_mm=(4200, 4500)
    )
    for role, rows in items.items():
        out[role] = [
            {"sku": r.sku, "name": r.name, "price": r.price}
            for r in rows
            if r.source_url
        ]
    if any(not v for v in out.values()):
        raise ValueError("상품 자료 없음")
    return out


def cases(db):
    for q, g in select_cases("pilot"):
        if g["category"] == "info":
            assert len(q["turns"]) == 1
            yield {
                "id": q["id"],
                "domain": q["domain"],
                "kind": "info",
                "turns": q["turns"],
                "gold": {
                    "terms": g["terms"],
                    "key": g["evidence"],
                    "intent": "spec" if q["domain"] == "pc" else None,
                },
            }
    for i in range(20):

        def row(d, k, question, g, i=i, **kw):
            return dict(
                id=f"site-{d}-{k}-{i:02}",
                domain=d,
                kind=k,
                turns=question if isinstance(question, list) else [question],
                gold=g,
                **kw,
            )

        def item(k, i=i):
            return db[k][i % len(db[k])]

        cpu = item("Ryzen" if i % 2 == 0 else "Ryzen 9")
        gpu = item("RTX")
        selected = {"cpu": cpu["id"], "gpu": gpu["id"]}
        total = cpu["price"] + gpu["price"]
        limit = total + [-80000, 0, 100000, 320000, 640000][i % 5] + (i // 5) * 10000
        state = survey(limit)
        question = [
            "지금까지 선택한 부품 합계와 잔액 알려줘",
            "현재 소계와 남은 예산 알려주세요",
            "지금 고른 부품 총액이 얼마야?",
            "이 견적 합계랑 잔액 알려줘",
            "선택한 부품 소계와 잔액은 얼마죠?",
        ][i % 5]
        yield row(
            "pc",
            "budget",
            question,
            {"total": total, "gap": limit - total},
            survey=state,
            selected=selected,
        )
        high = i % 4 < 2
        prices = {"cpu": cpu["price"], "gpu": gpu["price"]}
        if len(set(prices.values())) != 2:
            raise ValueError("비교 동률")
        role = (max if high else min)(prices, key=prices.get)
        side = "비싼" if high else "저렴한"
        question = [
            f"선택한 CPU와 GPU 중 어느 쪽이 더 {side} 건가요? 그 부품의 종류와 단가만 알려 주세요.",
            f"지금 담은 그래픽카드랑 프로세서를 비교해서 더 {side} 쪽의 부품 분류하고 가격을 알려줘.",
        ][i % 2]
        yield row(
            "pc",
            "choice",
            question,
            {"role": role, "amount": prices[role], "intent": "compare"},
            survey=survey(2500000),
            selected=selected,
        )
        fit_cpu = item("Ryzen 5 7600" if i % 2 else "Ryzen")
        ids = {"cpu": fit_cpu["id"], "motherboard": item("B650")["id"]}
        snap = pc._read(part_ids=ids.values())
        checks = pc._raw_checks(state, pc._resolve(snap, ids), snap)
        check = next(c for c in checks if c["check_type"] == "CPU_SUPPORT")
        yield row(
            "pc",
            "fit",
            [
                "현재 CPU와 메인보드가 호환되나요?",
                "선택한 메인보드가 이 프로세서를 지원하나요?",
                "지금 고른 CPU가 보드와 맞나요?",
                "이 보드에 CPU 장착 가능한가요?",
            ][i % 4],
            {"status": check["result"], "intent": "compatibility"},
            survey=survey(2000000),
            selected=ids,
        )
        budget = 140 + i * 5
        yield row(
            "pc",
            "memory",
            [
                f"게임용 본체 총예산을 {budget}만원으로 변경할게요.",
                [
                    "지금 확정한 본체 예산이 얼마야?",
                    "방금 정정한 전체 예산을 다시 알려 주세요.",
                    "지금 제 본체 총예산이 얼마였죠?",
                    "최종적으로 잡은 전체 예산만 말해 줘.",
                ][i % 4],
            ],
            {"amount": budget * 10000, "intent": "recall"},
            prior={"budget_krw": 1100000},
        )
        allowance = 140 + i * 4
        g = 95 + (i % 4) * 11
        c = 25 + (i % 5) * 6
        q = [
            f"본체 예산 {allowance}만원에서 GPU에 {g}만원, CPU에 {c}만원을 쓰면 나머지 부품 예산은 얼마 남아?",
            f"총 예산 {allowance}만원으로 CPU {c}만원이랑 그래픽카드 {g}만원을 배정하면 잔액이나 초과 금액은?",
            f"전체 예산 {allowance}만원이야. 그래픽카드 {g}만원, CPU {c}만원으로 잡을 때 다른 부품에 얼마를 쓸 수 있어?",
            f"본체에 {allowance}만원까지야. GPU {g}만원에 CPU {c}만원이면 예산에서 얼마 남는지 계산해 줘.",
        ][i % 4]
        yield row(
            "pc",
            "complex",
            q,
            {"gap": (allowance - g - c) * 10000},
            survey=survey(allowance * 10000),
        )

        basket = {k: item(k) for k in ("desk", "chair")}
        skus = {k: v["sku"] for k, v in basket.items()}
        subtotal = sum(v["price"] for v in basket.values())
        base = {
            "step": "pick",
            "room_mm": [4200, 4500],
            "wanted": list(basket),
            "budget_krw": max(900000, subtotal + 100000),
            "recommendation": "interpret",
        }
        q = [
            "지금 추천된 가구 전체 상품 합계가 얼마인가요?",
            "이 구성으로 두 가지 다 사면 총 얼마예요?",
            "지금 화면에 보이는 추천 상품 전체 가격만 알려 줘.",
            "추천받은 책상과 의자 합계 금액이 얼마야?",
        ][i % 4]
        yield row(
            "interior",
            "budget",
            q,
            {"total": subtotal, "intent": "price_current_basket"},
            screen=base | {"offered_skus": skus},
        )
        base = base | {
            "budget_krw": 600000 + i * 25000,
            "room_mm": [3800 + i * 20, 4500],
        }
        q = [
            "예산 안에서 책상하고 의자 후보를 추천해 주세요.",
            "지금 조건에 맞는 가구 조합을 보여줘. 아직 확정은 하지 마.",
            "이 방에 맞는 책상과 의자 추천 좀 해줄래?",
            "예산에 맞춰 다른 상품 후보도 보여 줘.",
        ][i % 4]
        yield row(
            "interior",
            "choice",
            q,
            {"limit": base["budget_krw"], "intent": "show_candidates"},
            screen=base,
        )
        width = 3900 + i * 30
        plan = {
            "room_mm": [width, 4000],
            "bed": [0, 0, 1100, 2000],
            "desk": [width - 1300, 0, 1300, 600],
            "chair_space": [width - 1100, 600, 650, 650],
            "passage": [900 if i % 2 else 1350, 0, 800, 3900],
            "keep_clear": [],
        }
        status = "blocked" if i % 2 else "passed"
        assert check_layout(parse_plan(plan)).status == status
        q = [
            "이 배치도에서 침대랑 통로가 겹치나요?",
            "지금 도면 기준으로 통로를 침대가 가로막는지 확인해 줘.",
            "침대와 통로가 겹치는지 배치 검사 결과를 알려주세요.",
        ][i % 3]
        yield row(
            "interior",
            "fit",
            q,
            {"status": status},
            plan=plan,
            screen={
                "step": "place",
                "room_mm": plan["room_mm"],
                "wanted": ["bed", "desk"],
                "budget_krw": 1000000,
            },
        )
        amount = 55 + i * 3
        yield row(
            "interior",
            "memory",
            [
                f"가구 전체 예산을 {amount}만원으로 바꿀게요.",
                [
                    "지금 가구 예산 얼마로 잡았지?",
                    "정정한 예산을 다시 알려줘.",
                    "방금 변경한 전체 예산이 얼마인가요?",
                    "현재 예산만 기억해서 알려주세요.",
                ][i % 4],
            ],
            {"amount": amount * 10000},
            prior={
                "basket": {
                    "active": True,
                    "budget": 420000,
                    "categories": ["desk", "chair"],
                },
                "requirements": {"room_mm": [4200, 4500]},
            },
        )
        fee = 12000 + 2000 * i
        limit = subtotal + [-12000, 0, 35000, 88000][i % 4] + fee
        label = "배송비" if i % 2 else "설치비"
        yield row(
            "interior",
            "complex",
            f"지금 담은 구성에 {label}가 {fee:,}원이면 합계랑 예산에서 남거나 초과하는 금액이 얼마예요?",
            {"total": subtotal + fee, "gap": limit - subtotal - fee},
            screen={
                "step": "quote",
                "room_mm": [4200, 4500],
                "wanted": list(skus),
                "budget_krw": limit,
                "selected_skus": skus,
            },
        )


def validate(rows):
    counts = Counter((x["domain"], x["kind"]) for x in rows)
    if (
        counts != {(d, k): PER_KIND for d in ("pc", "interior") for k in TYPES}
        or len({x["id"] for x in rows}) != TOTAL
    ):
        raise ValueError("시험 수량 불일치")
    if EXPANDED and len({tuple(x["turns"]) for x in rows}) != TOTAL:
        raise ValueError("중복 대화")
    return rows


def setup():
    if FRESH:
        raise ValueError("새 시험은 site_fresh.py에서 중복 검사 후 생성합니다.")
    ROOT.mkdir(exist_ok=True)
    if EXAM.exists():
        raise ValueError("고정 입력 보존")
    db = catalog()
    if EXPANDED:
        from site_expanded import expanded

        rows = validate(list(expanded(db)))
    else:
        rows = validate(list(cases(db)))
    (ROOT / "catalog.json").write_bytes(encode(db))
    EXAM.write_bytes(b"".join(encode(r) for r in rows))
    print(len(rows), Counter(r["gold"]["status"] for r in rows if r["kind"] == "fit"))


if __name__ == "__main__":
    os.umask(0o077)
    setup()
