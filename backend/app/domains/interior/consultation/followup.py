"""Server-owned references and fact checks for local furniture quote replies."""

import re
from dataclasses import dataclass
from decimal import Decimal

from .quote_dialogue import _BALANCE, _FURNISHING, _LABELS, _PICK, _REFERENCE
from .requirements import _SIZE, _dimensions


class QuoteHistory(list):
    """The model sees the usual message list. Only the server stores this snapshot."""

    def __init__(self, messages, snapshot):
        super().__init__(messages)
        self.snapshot = snapshot


_RECALL = re.compile(r"뭐|무엇|어느|어떤|기억|알려|짚어|말해|다시|정리|요약|맞[죠나]")
_OWN = re.compile(r"보유|그대로\s*(?:쓰|쓸|사용|둘)|남길|이미\s*있는|갖고\s*있는|집에\s*있는")
_WANTED = re.compile(r"(?:살|사기로\s*한|구매할|구매\s*예정인?|구입할)\s*(?:가구|품목)")
_LIMIT = re.compile(r"예산|한도")
_PRICE = re.compile(r"가격|제품\s*값|상품\s*값|물건값|대금|얼마[고예인]|값[은이과]")
_AFFORD = re.compile(r"살\s*수|살\s*만|구매\s*가능|예산\s*(?:안|내)|한도\s*(?:안|내)")
_FEE = re.compile(r"배송|설치비|반품|회수비|조립비")
_TOTAL = re.compile(r"합계|합산|총액|총\s*얼마|합쳐")
_ROOM = re.compile(r"방\s*(?:크기|치수|가로|세로|사이즈)|(?:방|공간).{0,6}몇\s*(?:m|미터)")
_MONEY = re.compile(
    r"(?<![\d.,])(?:(\d[\d,.]*)\s*만\s*)?(?:(\d[\d,.]*)\s*천\s*)?(?:(\d[\d,.]*)\s*)?원"
)


def asks_owned(question):
    return bool(
        _OWN.search(question)
        and (
            _RECALL.search(question)
            or re.search(r"가구(?:는|가|랑|와)?\s*\?$", question)
            or ("가구" in question and _LIMIT.search(question) and question.endswith("?"))
        )
    )


def memory_only(question):
    asks_limit = _LIMIT.search(question) and re.search(
        r"얼마|기억|뭐|다시|알려|정리|요약", question
    )
    asks_wanted = _WANTED.search(question) and _RECALL.search(question)
    purchase = (
        _PRICE.search(question)
        or _PICK.search(question)
        or _BALANCE.search(question)
        or _AFFORD.search(question)
        or re.search(r"\d\s*(?:만|천|원)|구매|사면|결제|그\s*제품", _WANTED.sub("", question))
    )
    return bool(
        (
            asks_owned(question)
            or asks_limit
            or asks_wanted
            or (_ROOM.search(question) and _RECALL.search(question))
        )
        and not purchase
    )


def dimensions(text):
    normalized = (
        text.lower()
        .replace("밀리미터", "mm")
        .replace("센티미터", "cm")
        .replace("미터", "m")
        .replace("곱하기", "×")
    )
    normalized = re.sub(r"[x×*]\s*(?=세로|길이|깊이)", " ", normalized)
    return [size for match in _SIZE.finditer(normalized) if (size := _dimensions(match))]


@dataclass
class QuoteFacts:
    items: dict
    budget: int | None
    remaining: int | None
    owned: list[str] | None
    state_budget: bool
    balance: bool
    total: bool
    reason: bool
    unavailable: str
    require_price: bool = True
    recall_room: bool = False
    room_mm: tuple | None = None
    choice: dict | None = None
    purpose: str | None = None
    kept: tuple = ()
    bare_balance: bool = False
    explain_conditions: bool = True
    wanted: tuple[str, ...] | None = None

    @classmethod
    def for_question(
        cls,
        question,
        basket,
        catalog,
        owned,
        *,
        budget_changed=False,
        policy=None,
        room_mm=None,
        preferences=None,
        preference_changed=False,
    ):
        recall = asks_owned(question)
        recall_wanted = _WANTED.search(question) and memory_only(question)
        recall_room = bool(
            _ROOM.search(question) and _RECALL.search(question) and memory_only(question)
        )
        choice = catalog.get("desk_selection")
        reason = bool(
            re.search(r"이유|왜", question)
            or (choice and (_PICK.search(question) or preference_changed))
        )
        total = bool(_TOTAL.search(question))
        balance = bool(_BALANCE.search(question) or _AFFORD.search(question) or budget_changed)
        # Leave policy, geometry and other advice to the existing evidence handlers.
        if policy:
            fee_labels = {"shipping_fee": "배송비", "installation_fee": "설치비"}
            if all(
                k in fee_labels and status in {"unavailable", "unpublished"}
                for k, status in policy.items()
            ):
                names = "·".join(fee_labels[k] for k in policy)
                return cls(
                    {},
                    basket.budget,
                    None,
                    None,
                    False,
                    False,
                    False,
                    False,
                    f"이 판매점의 {names} 금액은 아직 확인되지 않았어요. 이를 포함한 결제 금액도 미정이에요.",
                )
            return None
        if _FEE.search(question) or (
            not recall_room
            and re.search(r"배치|반입|통로|색상|사이즈|높이|폭|깊이", question)
            and not choice
        ):
            return None
        request = bool(
            _PRICE.search(question)
            or _PICK.search(question)
            or _REFERENCE.search(question)
            or balance
            or total
            or reason
        )
        items = catalog.get("items", {})
        remaining = catalog.get("remaining_krw")
        if choice and remaining is not None and remaining < 0 and reason:
            balance = True
        warning = ""
        if catalog.get("needs_reference"):
            warning = "어느 상품을 말씀하시는지 상품명을 알려 주세요."
        elif catalog.get("available") is False:
            warning = "판매점 상품 정보를 지금 확인할 수 없어요."
        elif catalog.get("missing") and request:
            referenced = catalog.get("referenced_items", {})
            names = list(referenced.values()) or catalog["missing"]
            warning = f"{', '.join(names)}은 현재 조건으로 구매 가능한 상품을 확인할 수 없어요."
        recall_budget = bool(_LIMIT.search(question) and (recall or memory_only(question)))
        if (
            warning
            or recall
            or recall_budget
            or recall_room
            or recall_wanted
            or (items and request)
        ):
            return cls(
                items if request and not warning else {},
                basket.budget,
                remaining,
                owned if recall else None,
                recall_budget,
                balance,
                total,
                reason,
                warning,
                wanted=tuple(_LABELS[role].split()[0] for role in basket.categories)
                if recall_wanted
                else None,
                require_price=bool(
                    _PRICE.search(question)
                    or len(items) != 1
                    or (not choice and not _BALANCE.search(question))
                ),
                recall_room=recall_room,
                room_mm=room_mm,
                choice=choice,
                purpose=(preferences or {}).get("purpose"),
                kept=tuple(owned),
                explain_conditions=bool(
                    re.search(r"왜|이유", question)
                    or not choice
                    or choice["basis"] not in {"wide", "compact"}
                ),
                bare_balance=bool(
                    _BALANCE.search(question)
                    and not _PRICE.search(question)
                    and not reason
                    and remaining is not None
                    and (
                        (remaining >= 0 and re.search(r"남|잔액", question))
                        or (remaining < 0 and re.search(r"부족|모자|초과", question))
                    )
                ),
            )
        return None

    def desk_reason(self):
        item = self.items["desk"]
        width, depth = item.get("width_mm"), item.get("depth_mm")
        size = f"({width / 10:g}×{depth / 10:g}cm)" if width and depth else ""
        room = (
            f"{self.room_mm[0] / 1000:g}×{self.room_mm[1] / 1000:g}m 방에서 "
            if self.room_mm
            else ""
        )
        kept = f"기존 {', '.join(self.kept)}를 계속 쓰실 때 " if self.kept else ""
        use = f"{self.purpose}용으로 " if self.purpose else ""
        basis = self.choice["basis"]
        other = self.choice.get("comparison", {})
        other_area = (other.get("width_mm") or 0) * (other.get("depth_mm") or 0)
        area = (width or 0) * (depth or 0)
        if basis == "wide" and area > other_area > 0:
            why = "가로·깊이 기준으로 더 넓은"
        elif basis == "compact" and 0 < area < other_area:
            why = "자리를 덜 차지하는"
        elif basis == "lowest_price" and other.get("price", 0) > item["price"]:
            why = "자리도 덜 차지하고 가격도 낮은" if 0 < area < other_area else "가격이 더 낮은"
        else:
            why = "확인한"
        return f"{room}{kept}{use}{why} {item['name']}{size}을 권해요."

    def sentences(self):
        parts = []
        if self.unavailable:
            parts.append(self.unavailable)
        elif self.items:
            desk_reason = self.reason and self.choice and self.choice["within_budget"]
            if desk_reason:
                parts.append(self.desk_reason())
                parts.append(f"가격은 {self.items['desk']['price']:,}원이에요.")
            elif len(self.items) == 1 and (
                self.require_price or self.reason or not self.balance or self.remaining is None
            ):
                item = next(iter(self.items.values()))
                parts.append(f"{item['name']} 가격은 {item['price']:,}원이에요.")
            elif len(self.items) > 1:
                prices = ", ".join(f"{v['name']} {v['price']:,}원" for v in self.items.values())
                parts.append(f"상품 가격은 {prices}이에요.")
            if (
                self.reason
                and not desk_reason
                and self.remaining is not None
                and self.remaining >= 0
            ):
                parts.append("현재 예산으로 구매할 수 있어 추천했어요.")
            if self.total and len(self.items) > 1:
                parts.append(
                    f"상품 합계는 {sum(i['price'] for i in self.items.values()):,}원이에요."
                )
            if self.balance and self.remaining is not None:
                if self.remaining < 0:
                    parts.append(f"예산보다 {-self.remaining:,}원 비싸요.")
                elif self.remaining == 0:
                    parts.append("예산과 정확히 맞아서 잔액은 0원이에요.")
                else:
                    parts.append(f"구매하면 {self.remaining:,}원이 남아요.")
            if desk_reason and self.balance and self.remaining is not None:
                parts[-2:] = [parts[-2].removesuffix("원이에요.") + "원이고, " + parts[-1]]
        if self.recall_room:
            parts.append(
                f"방 크기는 {self.room_mm[0] / 1000:g}×{self.room_mm[1] / 1000:g}m예요."
                if self.room_mm
                else "방 크기는 아직 확인되지 않았어요."
            )
        if self.owned is not None:
            parts.append(
                f"그대로 쓰시기로 한 가구는 {', '.join(self.owned)}입니다."
                if self.owned
                else "보유 가구는 아직 확인되지 않았어요."
            )
        if self.wanted is not None:
            parts.append(
                f"새로 살 가구는 {', '.join(self.wanted)}입니다."
                if self.wanted
                else "새로 살 가구는 아직 정하지 않았어요."
            )
        if self.state_budget and self.budget is not None:
            parts.append(f"현재 예산은 {self.budget:,}원이에요.")
        elif self.state_budget:
            parts.append("아직 예산을 말씀해 주시지 않았어요.")
        return parts

    def accepts(self, text):
        # Bind monetary mentions to their role, so a budget cannot be called a balance.
        if self.unavailable or self.owned == []:
            return False
        if re.search(
            r"부족하지|모자라지|초과하지|남지\s*않|배송비|설치비|(?:배치|설치)\s*가능", text
        ):
            return False
        amounts = []
        for match in _MONEY.finditer(text):
            if not any(match.groups()):
                continue
            try:
                value = sum(
                    Decimal((v or "0").replace(",", "")) * scale
                    for v, scale in zip(match.groups(), (10000, 1000, 1), strict=True)
                )
            except ArithmeticError:
                return False
            amounts.append((value, match))
        allowed = {self.budget}
        prices = {v["price"] for v in self.items.values()}
        comparison = (self.choice or {}).get("comparison", {})
        if comparison and comparison["name"] in text:
            if not self.reason and not any(i["name"] in text for i in self.items.values()):
                return False
            comparison_label = (
                re.escape(comparison["name"])
                + r"(?:의?\s*(?:가격|판매가))?[은는이가]?\s*[(：:]?\s*$"
            )
            quoted = [n for n, m in amounts if re.search(comparison_label, text[: m.start()])]
            if any(n != comparison["price"] for n in quoted):
                return False
            if quoted:
                prices.add(comparison["price"])
        allowed.update(prices)
        subtotal = sum(v["price"] for v in self.items.values())
        if self.items:
            allowed.add(subtotal)
            if self.remaining is not None:
                allowed.add(abs(self.remaining))
        if any(v not in allowed for v, _ in amounts):
            return False
        for n, m in amounts:
            prefix = text[: m.start()]
            if (
                re.search(r"(?:가격|판매가|상품가|물건값)[은는이가]?\s*$", prefix)
                and n not in prices
            ):
                return False
            if re.search(r"(?:한도|예산)[은는이가]?\s*$", prefix) and n != self.budget:
                return False
            if (
                re.search(r"(?:잔액|남는\s*(?:돈|금액))[은는이가]?\s*$", prefix)
                and n != self.remaining
            ):
                return False
        pairs = dimensions(text)
        if self.recall_room and (not self.room_mm or tuple(self.room_mm) not in pairs):
            return False
        for item in self.items.values():
            subject = (
                re.escape(item["name"])
                + r"(?:\s*\([^)]*\))?(?:의?\s*(?:판매가|상품가|가격|금액))?[은는이가]?\s*[:：(]?\s*$"
            )
            named_prices = [n for n, m in amounts if re.search(subject, text[: m.start()])]
            if any(n != item["price"] for n in named_prices):
                return False
            if self.require_price and not named_prices:
                stated_price = item["name"] in text and any(
                    n == item["price"]
                    and re.search(r"(?:가격|판매가)[은는이가]?\s*$", text[: m.start()])
                    for n, m in amounts
                )
                if not stated_price:
                    return False
        if self.wanted is not None:
            if self.owned is None and _OWN.search(text):
                return False
            # 보유와 구매를 한 목록으로 비교하면 두 역할을 바꿔 말해도 통과한다.
            kept, buying = set(), set()
            for clause in re.split(
                r"[.!?;\n]|(?:있고|이고|이며|하고 있고|입니다),?\s+|,\s*(?=새로|보유)", text
            ):
                names = _FURNISHING.findall(clause)
                if not names:
                    continue
                if re.search(r"처분|없|아니|않|말고|사지\s*마", clause):
                    return False
                has = bool(re.search(r"보유|이미|기존|있|그대로|갖|쓰고", clause))
                wants = bool(
                    re.search(r"구매|구입|새로\s*사|살\s*(?:가구|품목|계획|예정|거)", clause)
                )
                if has == wants:
                    return False
                (kept if has else buying).update(names)
            if kept != set(self.owned or ()) or buying != set(self.wanted):
                return False
        elif self.owned is not None and (
            set(_FURNISHING.findall(text)) != set(self.owned)
            or not re.search(r"보유|이미|기존|있|쓰|사용|그대로|남길|갖|가[진지]", text)
            or re.search(r"처분|새로\s*사|보유.{0,6}않|아니", text)
        ):
            return False
        if self.state_budget and not any(
            n == self.budget and re.search(r"(?:예산|한도)[은는이가]?\s*$", text[: m.start()])
            for n, m in amounts
        ):
            return False
        if self.total and not any(v == subtotal for v, _ in amounts):
            return False
        if self.reason and self.choice and self.choice["within_budget"]:
            item = self.items["desk"]
            size = (item.get("width_mm"), item.get("depth_mm"))
            if item["name"] not in text or (all(size) and size not in pairs):
                return False
            if (
                self.explain_conditions
                and self.purpose
                and self.purpose not in text
                and not (
                    self.purpose == "공부" and re.search(r"교재|책을|필기|학습|공책|노트", text)
                )
            ):
                return False
            other = self.choice.get("comparison", {})
            other_size = (other.get("width_mm"), other.get("depth_mm"))
            if any(p not in (size, self.room_mm, other_size) for p in pairs):
                return False
            if self.choice["basis"] == "wide" and not re.search(
                r"넓|펼|여유|넉넉|상판.{0,6}(?:커|큰)|(?:책|교재|서류).{0,10}(?:함께|같이|나란히)",
                text,
            ):
                return False
            if self.choice["basis"] == "compact" and not re.search(
                r"작|아담|좁|절약|덜|적게|콤팩트|컴팩트", text
            ):
                return False
            if (
                self.explain_conditions
                and self.room_mm
                and not re.search(r"방|공간|자리|차지", text)
            ):
                return False
        elif self.reason and not re.search(r"때문|예산.{0,10}(?:맞|안|내)|저렴|비교", text):
            return False
        if (
            self.remaining is not None
            and self.remaining < 0
            and re.search(r"예산\s*(?:안|내)|살\s*수\s*있|구매\s*가능", text)
        ):
            return False
        if (
            self.items
            and self.remaining is not None
            and self.remaining >= 0
            and re.search(r"살 수 없|구매할 수 없|구매가 불가능|예산(?:을|보다)\s*초과", text)
        ):
            return False
        for value, match in amounts:
            tail = text[match.end() : match.end() + 14]
            positive = re.match(r"[이가은는을를]?\s*(?:남|여유)", tail)
            negative = re.match(r"[이가은는을를]?\s*(?:모자|부족|초과|비싸|넘)", tail)
            if (positive and value != self.remaining) or (negative and -value != self.remaining):
                return False
        if self.balance and self.items and self.remaining is not None:
            if self.bare_balance and len(amounts) == 1:
                value, match = amounts[0]
                if (
                    value == abs(self.remaining)
                    and not text[: match.start()].strip()
                    and re.fullmatch(r"(?:이에요|예요|입니다|이요)?[. !]*", text[match.end() :])
                ):
                    return True
            direction = r"부족|모자|초과|비싸|넘" if self.remaining < 0 else r"남|잔액|여유"
            if self.remaining == 0 and re.search(
                r"(?:예산|한도)(?:과|와|에)\s*(?:정확히\s*)?(?:같|딱\s*맞)|남는\s*(?:돈|금액).{0,4}없",
                text,
            ):
                return True
            return any(
                value == abs(self.remaining)
                and (
                    re.match(r"[이가은는을를]?\s*(?:" + direction + r")", text[m.end() :])
                    or re.search(
                        (
                            r"(?:초과액|부족액|모자란 금액)"
                            if self.remaining < 0
                            else r"(?:잔액|남는 (?:돈|금액))"
                        )
                        + r"[은는이가]?\s*$",
                        text[: m.start()],
                    )
                )
                for value, m in amounts
            )
        return True
