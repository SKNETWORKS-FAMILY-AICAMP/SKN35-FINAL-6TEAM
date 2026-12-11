"""Rank the seller's in-stock furniture against retrieved product records and the room survey."""

import re
from functools import cache

from .catalog_sources import load_interior_catalog_points
from .quote_catalog import _available_items, _pair_fits


# Public references are shared. Seller-specific prices, inventory and eligibility are read per request.
@cache
def _references():
    return {p.payload["source_url"]: p.payload for p in load_interior_catalog_points()}


def _qualities(role, item, evidence, wishes):
    description = (
        " ".join((item.name, item.color or "", evidence["target"], item.product_type))
    ).casefold()
    if (color := wishes.get("colors", {}).get(role)) and not re.search(color, description):
        return None
    area = item.width_mm * item.depth_mm
    seat = re.search(r"(\d+)[- ]?(?:seat|인용)", description)
    seats = int(seat[1]) if seat else 0
    if role == "sofa" and wishes.get("seats") and seats != wishes["seats"]:
        return None
    if wishes.get("storage") and role in {"bed", "wardrobe", "desk"}:
        storage = bool(re.search(r"storage|drawer|shelv|수납|서랍|선반", description))
    else:
        storage = False
    surface = wishes.get("surface") if role == "desk" else None
    if surface == "compact":
        useful = -area
    elif role == "wardrobe":
        useful = item.width_mm * item.height_mm
    elif role == "sofa":
        useful = seats
    elif role == "chair":
        useful = int(bool(re.search(r"adjustable|lumbar|조절|요추", description)))
    else:
        useful = area
    return (int(storage), useful, -area)


def recommend(company_id, roles, room, budget, locked, wishes, *, ceiling_mm=None):
    catalog = _available_items(company_id, roles, room_mm=room, skus=locked)
    documents = _references()
    ranked = {}
    for role in roles:
        group = []
        for item in catalog[role]:
            doc = documents.get(item.source_url)
            if (
                not doc
                or item.price > budget
                or not item.height_mm
                or (ceiling_mm is not None and item.height_mm > ceiling_mm)
                or doc["chunk_key"] != f"INTCAT:IKEA:{item.sku}"
                or not item.width_mm
                or not item.depth_mm
            ):
                continue
            quality = _qualities(role, item, doc, wishes)
            if quality is not None:
                group.append((quality, item))
        if not group:
            return {}
        # Equal documented utility has equal rank, regardless of brand, price or catalog position.
        levels = {key: i for i, key in enumerate(sorted({quality for quality, _ in group}))}
        ranked[role] = [
            (levels[quality] / max(1, len(levels) - 1), item) for quality, item in group
        ]
    minimum = sum(min(p.price for _, p in ranked[r]) for r in roles)
    if minimum > budget:
        return {}
    # Retain both inexpensive and high-utility partial baskets to leave room for later roles.
    frontier = [(0.0, 0, ())]
    for role in roles:
        minimum -= min(p.price for _, p in ranked[role])
        # Products of equal price can have different footprints; keep both until the next room check.
        options = {}
        for score, cost, items in frontier:
            for gain, item in ranked[role]:
                price = cost + item.price
                if price + minimum > budget or any(
                    not _pair_fits(other, item, room) for other in items
                ):
                    continue
                basket = (*items, item)
                if sum(i.width_mm * i.depth_mm for i in basket) > room[0] * room[1]:
                    continue
                footprint = (
                    tuple(sorted(tuple(sorted((i.width_mm, i.depth_mm))) for i in basket))
                    if minimum
                    else ()
                )
                key = (price, footprint)
                if key not in options or score + gain > options[key][0]:
                    options[key] = (score + gain, price, basket)
        if not options:
            return {}
        frontier = sorted(options.values(), key=lambda option: (-option[0], option[1]))
        if minimum and len(roles) > 2 and len(frontier) > 64:
            # Keep economical and compact alternatives as well as the highest-ranked partial baskets.
            economical = sorted(frontier, key=lambda o: (o[1], -o[0]))[:16]
            compact = sorted(frontier, key=lambda o: sum(i.width_mm * i.depth_mm for i in o[2]))[
                :16
            ]
            frontier = list(dict.fromkeys(frontier[:32] + economical + compact))
    return dict(zip(roles, frontier[0][2], strict=True))


def preferences(history, text, desk):
    wishes = dict(desk)
    colors = {
        "화이트|흰색|하얀": "white|화이트|흰색",
        "블랙|검은색|검정": "black|블랙|검정",
        "회색|그레이": "gr[ae]y|회색|그레이",
        "베이지": "beige|베이지",
    }
    roles = {
        "소파": "sofa",
        "쇼파": "sofa",
        "침대": "bed",
        "옷장": "wardrobe",
        "식탁": "table",
        "의자": "chair",
        "책상": "desk",
    }
    for message in [*(m["content"] for m in history if m["role"] == "user"), text]:
        for clause in re.split(r"[.!?,]|그리고", message):
            for pattern, evidence in colors.items():
                if re.search(pattern, clause):
                    for noun, role in roles.items():
                        if noun in clause and not re.search(r"말고|제외|싫", clause):
                            wishes.setdefault("colors", {})[role] = evidence
            if seat := re.search(r"(\d|두|세|네)\s*인\s*용", clause):
                wishes["seats"] = {"두": 2, "세": 3, "네": 4}.get(seat[1]) or int(seat[1])
            if "수납" in clause:
                wishes["storage"] = not re.search(r"수납.{0,8}(?:필요\s*없|말고|싫)", clause)
    return wishes
