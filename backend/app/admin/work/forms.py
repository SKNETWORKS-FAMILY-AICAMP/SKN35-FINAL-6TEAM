"""담당이 돌려주는 폼. 값은 저장된 조회 결과에서 계산하고, 검사는 같은 계산을 다시 해 비교한다.

근거는 담당이 쓴 설명이 아니라 admin_tool_runs 에 남은 실제 조회 결과다.
"""

import json

from app.admin import store

VERSION = 1
QUANTITY_RULE = "max(발주수량, 안전재고-현재고)"


def _by_part(items: list[dict]) -> dict[int, dict]:
    return {item["part_id"]: item for item in items}


def _stock_for(snapshot: dict, part_ids: list[int]) -> list[dict]:
    found = _by_part(snapshot["items"])
    missing = [p for p in part_ids if p not in found]
    if missing:
        raise ValueError(f"조회 결과에 없는 부품: {missing}")
    return [found[p] for p in part_ids]


def _quote_check(request: dict, data: dict) -> dict:
    quote = data["read_quote"]
    if quote["quote_id"] != int(request["quote_id"]):
        raise ValueError("요청한 견적의 조회 결과가 아닙니다.")
    items_total = sum(item["quantity"] * item["unit_price"] for item in quote["items"])
    return {
        "quote_total": quote["total_amount"],
        "items_total": items_total,
        "matched": bool(quote["items"]) and items_total == quote["total_amount"],
    }


def _stock_change(request: dict, data: dict) -> dict:
    quantities = {int(p): n for p, n in request["quantities"].items()}
    changes = []
    for item in _stock_for(data["read_stock"], sorted(quantities)):
        n, before = quantities[item["part_id"]], item["on_hand"]
        changes.append(
            {
                "part_id": item["part_id"],
                "delta": -n,
                "before": before,
                "after": None if before is None else before - n,
            }
        )
    return {"changes": changes}


def _stock_check(request: dict, data: dict) -> dict:
    return {
        "items": [
            {
                "part_id": i["part_id"],
                "on_hand": i["on_hand"],
                "safety_stock": i["safety_stock"],
                "short": i["on_hand"] < i["safety_stock"] if i["registered"] else None,
            }
            for i in _stock_for(data["read_stock"], sorted(int(p) for p in request["part_ids"]))
        ]
    }


def _purchase_order(request: dict, data: dict) -> dict:
    parts = _by_part(data["read_parts"]["items"])
    lines = []
    for item in _stock_for(data["read_stock"], sorted(int(p) for p in request["part_ids"])):
        if not item["registered"] or item["part_id"] not in parts:
            raise ValueError(f"발주할 수 없는 부품: {item['part_id']}")
        part = parts[item["part_id"]]
        # 원가가 팀 데이터에 없어 단가·합계는 비운다. 참고 판매가는 원가가 아니다.
        lines.append(
            {
                "part_id": item["part_id"],
                "name": part["name"],
                "quantity": max(item["order_qty"], item["safety_stock"] - item["on_hand"]),
                "unit_price": None,
                "amount": None,
                "reference_price": part["reference_price"],
            }
        )
    return {"lines": lines, "quantity_rule": QUANTITY_RULE}


# 폼 → (필요한 조회, 계산). 필드의 대표 근거는 첫 번째 조회다.
FORMS = {
    "QUOTE_CHECK": (("read_quote",), _quote_check),
    "STOCK_CHANGE": (("read_stock",), _stock_change),
    "STOCK_CHECK": (("read_stock",), _stock_check),
    "PURCHASE_ORDER": (("read_stock", "read_parts"), _purchase_order),
}


def _plain(value):
    return json.loads(store.dumps(value))


def build(form_id: str, request: dict, snapshots: dict) -> dict:
    names, compute = FORMS[form_id]
    for name in names:
        if not snapshots[name].ok:
            raise ValueError(snapshots[name].error or "조회에 실패했습니다.")
    values = compute(request, {name: _plain(snapshots[name].result) for name in names})
    sources = {name: snapshots[name].tool_run_id for name in names}
    return {
        "form_id": form_id,
        "version": VERSION,
        "request": request,
        "sources": sources,
        "fields": {
            key: {"value": value, "tool_run_id": sources[names[0]]} for key, value in values.items()
        },
    }


def check(
    db, run_id: int, form_id: str, request: dict, response: dict, after: int = 0
) -> list[str]:
    """빈 목록이면 통과. after 이하의 조회 번호는 요청 전에 만든 낡은 근거라 받지 않는다."""
    names, compute = FORMS[form_id]
    try:
        if response["form_id"] != form_id or response["version"] != VERSION:
            return ["폼 ID·버전이 요청과 다릅니다."]
        if _plain(response["request"]) != _plain(request):
            return ["요청 내용이 다릅니다."]
        data = {}
        for name in names:
            if response["sources"][name] <= after:
                return [f"{name}: 요청 이전 조회는 근거로 쓸 수 없습니다."]
            found = db.execute(
                "SELECT result FROM admin_tool_runs WHERE tool_run_id = ? AND run_id = ? AND tool = ? AND ok = 1",
                (response["sources"][name], run_id, name),
            ).fetchone()
            if found is None:
                return [f"{name} 근거가 이 실행의 성공한 조회가 아닙니다."]
            data[name] = store.loads(found[0], {})
        expected = _plain(compute(request, data))
        fields = response["fields"]
        errors = [f"필드가 없습니다: {key}" for key in expected if key not in fields]
        errors += [f"정의에 없는 필드: {key}" for key in fields if key not in expected]
        for key, value in expected.items():
            if key not in fields:
                continue
            # 문자열로 비교해 1 과 true, 1 과 1.0 을 같은 값으로 보지 않는다.
            if store.dumps(_plain(fields[key]["value"])) != store.dumps(value):
                errors.append(f"값이 조회 결과와 다릅니다: {key}")
            if fields[key]["tool_run_id"] != response["sources"][names[0]]:
                errors.append(f"근거 번호가 다릅니다: {key}")
        return errors
    except (KeyError, TypeError, ValueError, AttributeError) as failure:
        return [f"폼 형식 오류: {failure}"]
