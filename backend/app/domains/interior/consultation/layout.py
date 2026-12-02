"""Check the measured rectangles in a proposed furniture layout."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Literal


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    width: int
    depth: int

    def __post_init__(self) -> None:
        if any(type(value) is not int for value in (self.x, self.y, self.width, self.depth)):
            raise ValueError("좌표와 치수는 mm 단위 정수로 입력해 주세요.")
        if min(self.width, self.depth) <= 0:
            raise ValueError("너비와 깊이는 0보다 커야 합니다.")

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.depth

    def overlaps(self, other: Rect) -> bool:
        return max(self.x, other.x) < min(self.right, other.right) and max(self.y, other.y) < min(
            self.bottom, other.bottom
        )

    def shares_edge(self, other: Rect) -> bool:
        return (
            (self.right == other.x or other.right == self.x)
            and max(self.y, other.y) < min(self.bottom, other.bottom)
        ) or (
            (self.bottom == other.y or other.bottom == self.y)
            and max(self.x, other.x) < min(self.right, other.right)
        )


@dataclass(frozen=True)
class LayoutPlan:
    room_mm: tuple[int, int]
    bed: Rect
    desk: Rect
    chair_space: Rect
    divider: Rect | None
    keep_clear: tuple[Rect, ...]
    passage: Rect


@dataclass(frozen=True)
class LayoutCheck:
    status: Literal["passed", "blocked"]
    passage_mm: int
    reasons: tuple[str, ...]


def _rectangle(value: object, label: str) -> Rect:
    if not isinstance(value, list | tuple) or len(value) != 4:
        raise ValueError(f"{label}은 [x, y, 너비, 깊이] 순서로 입력해 주세요.")
    try:
        return Rect(*value)
    except ValueError as exc:
        raise ValueError(f"{label} 입력 오류. {exc}") from exc


def parse_plan(data: dict) -> LayoutPlan:
    """Read room coordinates from a corner of the measured floor, in millimetres."""
    if not isinstance(data, dict):
        raise ValueError("배치 도면은 JSON 객체로 입력해 주세요.")
    required = {"room_mm", "bed", "desk", "chair_space", "keep_clear", "passage"}
    if missing := required - data.keys():
        raise ValueError(f"배치 도면에 필요한 항목이 빠져 있습니다. {', '.join(sorted(missing))}")
    if extra := data.keys() - (required | {"divider"}):
        raise ValueError(
            f"배치 도면에 알 수 없는 항목이 있습니다. {', '.join(sorted(map(str, extra)))}"
        )

    room = data["room_mm"]
    if (
        not isinstance(room, list | tuple)
        or len(room) != 2
        or any(type(value) is not int or value <= 0 for value in room)
    ):
        raise ValueError("방 크기는 [너비, 깊이] 순서로 양의 mm 단위 정수 두 개를 입력해 주세요.")

    zones = data["keep_clear"]
    if not isinstance(zones, list | tuple):
        raise ValueError("문·창·서랍 개폐 구역은 직사각형 목록으로 입력해 주세요.")

    divider = data.get("divider")
    return LayoutPlan(
        room_mm=(room[0], room[1]),
        bed=_rectangle(data["bed"], "침대"),
        desk=_rectangle(data["desk"], "책상"),
        chair_space=_rectangle(data["chair_space"], "의자 사용 공간"),
        divider=_rectangle(divider, "파티션") if divider is not None else None,
        keep_clear=tuple(_rectangle(zone, f"개폐 구역 {i}") for i, zone in enumerate(zones, 1)),
        passage=_rectangle(data["passage"], "통로"),
    )


def check_layout(plan: LayoutPlan, *, min_passage_mm: int | None = None) -> LayoutCheck:
    """Check the supplied footprints and corridor segment against measured boundaries."""
    if min_passage_mm is not None and (type(min_passage_mm) is not int or min_passage_mm <= 0):
        raise ValueError("희망 통로 폭은 양의 mm 단위 정수로 입력해 주세요.")

    width, depth = plan.room_mm
    furniture = [("침대", plan.bed), ("책상", plan.desk), ("의자 사용 공간", plan.chair_space)]
    if plan.divider is not None:
        furniture.append(("파티션", plan.divider))

    clear_zones = [(f"개폐 구역 {i}", zone) for i, zone in enumerate(plan.keep_clear, 1)]
    reasons = []
    for name, rect in [*furniture, *clear_zones, ("통로", plan.passage)]:
        if rect.x < 0 or rect.y < 0 or rect.right > width or rect.bottom > depth:
            reasons.append(f"{name} 영역이 방 안쪽 경계를 벗어납니다.")

    for (first, left), (second, right) in combinations(furniture, 2):
        if left.overlaps(right):
            reasons.append(f"{first} 영역과 {second} 영역이 겹칩니다.")

    if not plan.chair_space.shares_edge(plan.desk):
        reasons.append("의자 사용 공간은 책상 가장자리의 일부와 맞닿아야 합니다.")

    for name, rect in furniture:
        if rect.overlaps(plan.passage):
            reasons.append(f"{name} 영역이 통로를 침범합니다.")
        for zone_name, zone in clear_zones:
            if rect.overlaps(zone):
                reasons.append(f"{name} 영역이 {zone_name}과 겹칩니다.")

    # A door swing can cross the indicated passage while the door is moving.
    passage_mm = min(plan.passage.width, plan.passage.depth)
    if min_passage_mm is not None and passage_mm < min_passage_mm:
        reasons.append(f"입력한 통로 폭 {passage_mm}mm가 희망 폭 {min_passage_mm}mm보다 좁습니다.")

    return LayoutCheck("blocked" if reasons else "passed", passage_mm, tuple(reasons))
