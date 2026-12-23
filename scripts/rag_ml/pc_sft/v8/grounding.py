"""맥북에서 기존 카탈로그·제조사 근거와 서버 판정으로 상담 입력을 만든다."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))

from app.domains.hardware.ingestion.fit_specs import fit_updates  # noqa: E402
from app.domains.hardware.pc_consultation import (  # noqa: E402
    catalog,
    parts_db,
    quote_answers,
    reviewed_documents,
)
from app.rag.search import search  # noqa: E402


def board_evidence(part, points):
    """회사 범위가 적용된 parts_db 스냅샷 한 행에 일치하는 문서만 허용한다."""
    if part["company_id"] != parts_db.SHOP_COMPANY_ID or part["category"] != "motherboard":
        return None
    review = reviewed_documents.catalog_fit().get(part["source_key"])
    if not review or review["category"] != part["category"]:
        return None
    model = part["model_number"]
    ram = part["specs"].get("ram_type")
    if model != review.get("match_model") or not ram or ram != review["specs"].get("ram_type"):
        return None
    candidates = [p for p in points if p.payload["source_url"] == review["source_url"]]
    hits = search(candidates, model + " 메모리", limit=len(candidates))
    docs = [
        h.point.payload
        for h in hits
        if h.point.payload["verification_status"] == "verified"
        and model.casefold() in h.point.payload["chunk_text"].casefold()
        and ram in h.point.payload["chunk_text"]
        and h.point.payload["metadata"].get("source_sha256")
    ]
    if len(docs) != 1:
        return None
    doc = docs[0]
    return dict(
        model=model,
        board=int(ram.removeprefix("DDR")),
        chunk=doc["chunk_key"],
        url=doc["source_url"],
        source_sha256=doc["metadata"]["source_sha256"],
    )


def offline_boards():
    # DB 적재 원본에 실제 조회 경로와 동일한 SKU 검사를 적용한다. 가격·주문을 읽지 않는다.
    records = json.loads((ROOT / "data/hardware/docyx_compatibility.json").read_bytes())["parts"]
    reviews = reviewed_documents.catalog_fit()
    points = reviewed_documents.manufacturer_points()
    result = []
    for row in records:
        key = row["source_key"]
        if row["category"] != "motherboard" or key not in reviews:
            continue
        specs = row["specs"] | {
            "_provenance": dict(source="docyx", source_key=key, raw_name=row["raw_name"])
        }
        updates = fit_updates(specs, row["category"], row["model_number"], reviews[key])
        part = row | dict(company_id=parts_db.SHOP_COMPANY_ID, specs=specs | updates)
        if evidence := board_evidence(part, points):
            result.append(evidence)
    return sorted(result, key=lambda x: x["chunk"])


def check_pair(kind, first, second):
    rows = [
        dict(id=i, category=role, specs=specs, name=role)
        for i, (role, specs) in enumerate((first, second), 1)
    ]
    checks = catalog.validate_selection({r["category"]: r["id"] for r in rows}, rows)
    return next(c["result"] for c in checks if c["check_type"] == kind)


def totals(budget, prices):
    items = [
        dict(
            part_name_snapshot="가상 항목",
            quantity=qty,
            unit_price=cost,
            price_status="unconfirmed",
            price_basis="synthetic",
        )
        for qty, cost in prices
    ]
    if any(type(n) is not int or n <= 0 for pair in prices for n in pair):
        raise ValueError("가상 견적 입력 오류")
    return quote_answers.progress(budget, items, [])


def difference(value, unit, positive, negative):
    return "동일" if not value else f"{positive if value > 0 else negative} {abs(value)}{unit}"


def facts(kind, e):
    """평가 레이블을 프롬프트에 넣지 않고 원시 조건으로부터 판정 정보를 만든다."""
    if kind == "clearance":
        limit, size = e["limit"], e["size"]
        gpu = e["part"] == "그래픽카드"
        status = check_pair(
            "GPU_CLEARANCE" if gpu else "COOLER_CLEARANCE",
            ("case", {"max_gpu_length_mm" if gpu else "max_cpu_cooler_mm": limit}),
            ("gpu", {"length_mm": size}) if gpu else ("cooler", {"height_mm": size}),
        )
        field = "그래픽카드 길이" if gpu else "쿨러 높이"
        if status != ("PASS" if size <= limit else "FAIL"):
            raise ValueError("치수 검증 결과 불일치")
        return f"{field} {size}mm / 케이스 한도 {limit}mm / 해당 치수 {status} / " + difference(
            limit - size, "mm", "여유", "초과"
        )
    if kind == "standard":
        b, r = e["board"], e["ram"]
        status = check_pair(
            "RAM_TYPE", ("motherboard", {"ram_type": f"DDR{b}"}), ("ram", {"ram_type": f"DDR{r}"})
        )
        if status != ("PASS" if b == r else "FAIL"):
            raise ValueError("메모리 판정 불일치")
        return (
            f"보드 {e['model']} DDR{b} / 보유 램 DDR{r} / 세대만 {status} / 개별 키트 검증 미확인"
        )
    if kind == "quote":
        before, delta = e["before"], e["delta"]
        prices = [(1, before), (1, delta)] if delta > 0 else [(1, before + delta)]
        net = totals(before, prices)["subtotal_krw"]
        return f"이전 합계 {before:,}원 / {e['part']} {'추가' if delta > 0 else '제외'} {abs(delta):,}원 / 변경 합계 {net:,}원"
    if kind == "balance":
        spent = e["spent"]
        qty = e["quantity"]
        total = totals(e["limit"] * 10000, [(1, (spent - qty * 3) * 10000), (qty, 30000)])
        return (
            f"한도 {e['limit']}만 원 / {e['part']} {qty}개 포함 소계 {total['subtotal_krw'] // 10000}만 원 / "
            + difference(total["remaining_krw"] // 10000, "만 원", "잔액", "초과")
        )
    if kind == "stock":
        have, need = e["have"], e["need"]
        return (
            f"{e['part']} 요청 {need}개 / 재고 {have}개 / 전량 {'가능' if have >= need else '불가'} / "
            + difference(have - need, "개", "주문 후 잔여", "부족")
            + " / 입고일 미확인"
        )
    if kind == "correction":
        return f"최종 승인 {e['amount']}만 원 / 이전 제안 {e['old']}만 원 폐기"
    if kind == "reuse":
        return f"재사용 {', '.join(e['keep'])} / 신규 구매 {', '.join(e['buy'])} / 장착 가능 여부 미검증"
    if kind == "needs":
        return (
            f"확정 예산 {e['budget']}만 원" if e["budget"] else "예산 미정"
        ) + " / 모니터 포함 여부 미정"
    if kind == "dispatch":
        return (
            e["part"]
            + " / 출고 "
            + (e["day"] + " 예정" if e["day"] else "미정")
            + " / 도착일 미확인"
        )
    if kind == "performance":
        return f"{e['game']} / 실측은 {e['measured']} 평균 {e['fps']} FPS만 존재 / 성능 보장 없음"
    raise ValueError(kind)
