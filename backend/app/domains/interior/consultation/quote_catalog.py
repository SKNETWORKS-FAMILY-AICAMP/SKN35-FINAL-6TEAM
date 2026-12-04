"""Price customer-requested furniture from the current seller's available catalog."""

import json
from contextlib import closing
from dataclasses import dataclass
from functools import cache
from itertools import product

from app.core.config import REPO_ROOT
from app.db.connection import get_pooled_connection
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID

_CATEGORIES = {
    "bed": "bed",
    "desk": "desk",
    "chair": "chair_stool_bench",
    "wardrobe": "wardrobe",
    "sofa": "sofa",
    "table": "table",
}
_TABLE_TYPES = {"table", "extendable table", "dining table", "folding table", "gateleg table"}
_CHAIR_TYPES = {"chair", "folding chair", "office chair", "desk chair", "dining chair"}


@dataclass(frozen=True)
class QuoteItem:
    name: str
    sku: str
    price: int
    width_mm: int | None
    depth_mm: int | None
    color: str
    source_url: str | None = None


@cache
def _demo_urls() -> dict[str, str]:
    with (REPO_ROOT / "docs/database/interior-catalog-sources.jsonl").open(encoding="utf-8") as f:
        rows = (json.loads(line) for line in f if line.strip())
        return {row["sku"]: row["source_url"] for row in rows}


def _is_requested_item(role: str, category: str, product_type: str) -> bool:
    if role == "chair" and category == "chair_stool_bench":
        return product_type in _CHAIR_TYPES
    if role == "table" and product_type:
        return product_type in _TABLE_TYPES or product_type in {"식탁", "테이블"}
    if role == "bed":
        return not any(word in product_type for word in ("loft", "desk", "bunk", "2층"))
    return True


def _measure(specs: dict, key: str) -> int | None:
    value = specs.get(key)
    return value if type(value) is int and value > 0 else None


def _orientations(item: QuoteItem):
    if item.width_mm and item.depth_mm:
        yield item.width_mm, item.depth_mm
        if item.width_mm != item.depth_mm:
            yield item.depth_mm, item.width_mm


def _pair_fits(first: QuoteItem, second: QuoteItem, room_mm: tuple[int, int]) -> bool:
    width, depth = room_mm
    for (w1, d1), (w2, d2) in product(_orientations(first), _orientations(second)):
        if (w1 + w2 <= width and max(d1, d2) <= depth) or (
            max(w1, w2) <= width and d1 + d2 <= depth
        ):
            return True
    return False


def find_quote_items(
    company_id: int, categories: tuple[str, ...], *, room_mm: tuple[int, int] | None = None
) -> dict[str, QuoteItem]:
    if type(company_id) is not int or not 0 < company_id < 2**64:
        raise ValueError("견적을 조회할 판매사의 기업 번호를 확인해 주세요.")
    if not categories:
        return {}
    if any(role not in _CATEGORIES for role in categories):
        raise ValueError("지원하는 가구 견적 품목을 선택해 주세요.")
    eligible: dict[str, list[QuoteItem]] = {role: [] for role in categories}
    roles_by_category = {_CATEGORIES[role]: role for role in eligible}
    if "chair" in eligible:
        roles_by_category["chair"] = "chair"
    placeholders = ", ".join(["%s"] * len(roles_by_category))
    with closing(get_pooled_connection()) as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT i.category,i.name,i.sku,i.price,i.specs,i.color "
            "FROM buildwise_interior.catalog_items i "
            "JOIN buildwise_interior.companies c ON c.company_id=i.company_id "
            "WHERE i.company_id=%s AND CAST(c.domain_id AS BINARY)='interior' "
            f"AND i.category IN ({placeholders}) AND i.stock>0 AND i.price>0 "
            "ORDER BY i.price,i.sku",
            (company_id, *roles_by_category),
        )
        rows = cursor.fetchall()
    urls = _demo_urls() if company_id == INTERIOR_COMPANY_ID and rows else {}
    for category, name, sku, price, raw, color in rows:
        specs = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
        if not isinstance(specs, dict):
            continue
        role = roles_by_category[category]
        if not _is_requested_item(role, category, str(specs.get("product_type") or "").casefold()):
            continue
        item = QuoteItem(
            name,
            sku,
            int(price),
            _measure(specs, "width_mm"),
            _measure(specs, "depth_mm"),
            color,
            urls.get(sku),
        )
        if room_mm and not any(w <= room_mm[0] and d <= room_mm[1] for w, d in _orientations(item)):
            continue
        eligible[role].append(item)
    cheapest = {role: items[0] for role, items in eligible.items() if items}
    if not room_mm or len(eligible) != 2 or len(cheapest) != 2:
        return cheapest

    # Two axis-aligned rectangles can share a floor if a vertical or horizontal line separates them.
    first, second = eligible
    pair = None
    best_total = None
    for left in eligible[first]:
        if best_total is not None and left.price + cheapest[second].price >= best_total:
            break
        for right in eligible[second]:
            total = left.price + right.price
            if best_total is not None and total >= best_total:
                break
            if _pair_fits(left, right, room_mm):
                pair, best_total = {first: left, second: right}, total
                break
    return pair or {}
