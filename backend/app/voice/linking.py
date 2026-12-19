"""정규화한 글 속 상품 언급을 회사 카탈로그의 상품군에 잇습니다.

확정은 카탈로그에 정확히 하나가 있을 때만 합니다. 숫자는 비슷하다고 고치지 않습니다.
- linked: 정확히 하나
- variants: 같은 번호의 변형이 여럿(RTX 3060 12GB·8GB). 고르지 않고 원문대로 보내며 후보만 보여 줍니다
- confirm: 카탈로그에 없고 가까운 후보가 있거나 번호를 못 알아들음. 보내기 전에 고객에게 묻습니다
- unknown: 카탈로그에 없고 가까운 후보도 없음. 원문대로 보냅니다
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

Status = Literal["linked", "variants", "confirm", "unknown"]


@dataclass(frozen=True)
class Family:
    """카탈로그의 상품군 하나. GPU 는 칩셋, CPU 는 모델 번호, 인테리어는 시리즈입니다."""

    kind: str
    name: str
    display: str
    full_key: str
    bare_key: str = ""
    base_full: str = ""
    base_bare: str = ""
    group: str = ""
    number: str = ""
    suffix: str = ""
    count: int = 1


@dataclass(frozen=True)
class Span:
    """정규화한 글에서 찾은 상품 언급."""

    start: int
    end: int
    surface: str
    kind: str | None
    full_key: str
    bare_key: str
    group: str = ""
    number: str = ""
    suffix: str = ""
    has_prefix: bool = False
    incomplete: bool = False
    fuzzy_to: str | None = None


@dataclass
class Linked:
    span: Span
    status: Status
    families: list[Family] = field(default_factory=list)
    candidates: list[Family] = field(default_factory=list)


class CatalogIndex:
    def __init__(self, families: Iterable[Family], *, status: str = "ok", company_id: int = 0):
        self.status = status
        self.company_id = company_id
        self.families = list(families)
        self._full: dict[str, list[Family]] = defaultdict(list)
        self._bare: dict[str, list[Family]] = defaultdict(list)
        self._base_full: dict[str, list[Family]] = defaultdict(list)
        self._base_bare: dict[str, list[Family]] = defaultdict(list)
        self._by_name: dict[str, Family] = {}
        for family in self.families:
            self._full[family.full_key].append(family)
            if family.bare_key:
                self._bare[family.bare_key].append(family)
            if family.base_full and family.base_full != family.full_key:
                self._base_full[family.base_full].append(family)
            if family.base_bare and family.base_bare != family.bare_key:
                self._base_bare[family.base_bare].append(family)
            self._by_name[family.name] = family

    @classmethod
    def unavailable(cls, company_id: int = 0) -> CatalogIndex:
        return cls((), status="unavailable", company_id=company_id)

    @property
    def model_numbers(self) -> frozenset[int]:
        return frozenset(int(f.number) for f in self.families if f.number.isdigit())

    def family(self, name: str) -> Family | None:
        return self._by_name.get(name)

    def _kind_ok(self, span: Span, family: Family) -> bool:
        return span.kind is None or family.kind == span.kind

    def lookup(self, span: Span) -> list[Family]:
        exact = self._full if span.has_prefix else self._bare
        base = self._base_full if span.has_prefix else self._base_bare
        key = span.full_key if span.has_prefix else span.bare_key
        found = [f for f in exact.get(key, []) if self._kind_ok(span, f)]
        if not found:
            found = [f for f in base.get(key, []) if self._kind_ok(span, f)]
        return _unique(found)

    def near(self, span: Span, limit: int = 3) -> list[Family]:
        """번호가 한 자리 다르거나 접미사만 다른 상품군. 확인 후보로만 씁니다."""
        if not span.number:
            return []
        scored: list[tuple[float, str, Family]] = []
        for family in self.families:
            if not family.number or not self._kind_ok(span, family):
                continue
            if span.group and family.group != span.group:
                continue
            if family.number == span.number and family.suffix == span.suffix:
                score = -1.0  # 등급만 다름(라이젠 7 9900X → 라이젠 9 9900X)
            elif family.number == span.number and family.suffix != span.suffix:
                score = 0.0
            elif family.suffix == span.suffix and _within_one(family.number, span.number):
                score = 1 + abs(int(family.number) - int(span.number)) / 1_000_000
            else:
                continue
            scored.append((score, family.display, family))
        scored.sort(key=lambda item: (item[0], item[1]))
        return _unique(f for _, _, f in scored)[:limit]


def _unique(families: Iterable[Family]) -> list[Family]:
    seen: dict[str, Family] = {}
    for family in families:
        seen.setdefault(family.display, family)
    return list(seen.values())


def _within_one(a: str, b: str) -> bool:
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) == 1
    short, long = sorted((a, b), key=len)
    return any(long[:i] + long[i + 1 :] == short for i in range(len(long)))


def link(spans: Iterable[Span], index: CatalogIndex) -> list[Linked]:
    results: list[Linked] = []
    for span in spans:
        if span.fuzzy_to:
            family = index.family(span.fuzzy_to)
            results.append(Linked(span, "confirm", candidates=[family] if family else []))
            continue
        if span.incomplete:
            results.append(Linked(span, "confirm"))
            continue
        found = index.lookup(span)
        if len(found) == 1:
            results.append(Linked(span, "linked", families=found))
        elif found:
            results.append(Linked(span, "variants", families=found))
        else:
            near = index.near(span)
            results.append(Linked(span, "confirm" if near else "unknown", candidates=near))
    return results


def rewrite(text: str, linked: list[Linked]) -> str:
    """연결한 언급을 카탈로그 표기로 바꿉니다("5070" → "RTX 5070"). 나머지 글은 그대로입니다."""
    pieces: list[str] = []
    cursor = 0
    for item in sorted(linked, key=lambda x: x.span.start):
        if item.status != "linked" or item.span.start < cursor:
            continue
        display = item.families[0].display
        if _compact(item.span.surface) == _compact(display):
            continue
        pieces.append(text[cursor : item.span.start])
        pieces.append(display)
        cursor = item.span.end
    pieces.append(text[cursor:])
    return "".join(pieces)


def replace_span(text: str, span: Span, display: str) -> str:
    return text[: span.start] + display + text[span.end :]


def _compact(value: str) -> str:
    return "".join(value.split()).replace("-", "").upper()
