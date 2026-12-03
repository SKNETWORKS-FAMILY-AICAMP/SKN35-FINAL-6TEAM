"""Furniture products and stateless consultation turns for a signed-in customer."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.contracts.pc_consult import Input

type FurnitureRole = Literal["bed", "desk", "chair", "wardrobe", "sofa", "table"]
Millimetres = Annotated[int, Field(strict=True, gt=0, le=100_000)]
Coordinate = Annotated[int, Field(strict=True, ge=-100_000, le=100_000)]
Rectangle = tuple[Coordinate, Coordinate, Millimetres, Millimetres]


class FurnitureProductOut(BaseModel):
    sku: str
    role: FurnitureRole
    name: str
    product_type: str | None
    color: str
    price: int
    width_mm: int | None
    depth_mm: int | None
    height_mm: int | None
    image_url: str | None
    source_url: str | None
    stock: int


class FurnitureProductsOut(BaseModel):
    price_note: str | None = Field(
        description="가격을 읽은 기준. 시연 판매사가 아니면 판매사 등록 가격이라 비어 있습니다."
    )
    items: list[FurnitureProductOut]


class FurnitureRequirements(Input):
    """Conditions the engine heard so far. The browser returns them unchanged."""

    active: bool = False
    area_pyeong: str | None = Field(default=None, pattern=r"^\d{1,4}(\.\d{1,4})?$")
    room_mm: tuple[Millimetres, Millimetres] | None = None
    bed_mm: tuple[Millimetres, Millimetres] | None = None
    desk_mm: tuple[Millimetres, Millimetres] | None = None
    chair_mm: Millimetres | None = None
    passage_mm: Millimetres | None = None
    divider_mm: Millimetres | None = None
    intent: Literal["privacy", "zone"] | None = None
    ceiling_drilling: bool | None = None
    divider_topic: Literal["파티션 책상", "독립형 스크린", "접착식 커튼 레일"] | None = None
    rail_manufacturer: str | None = Field(default=None, max_length=100)


class FurnitureBasket(Input):
    active: bool = False
    budget: int | None = Field(default=None, strict=True, gt=0, le=10**15)
    categories: tuple[FurnitureRole, ...] = Field(default=(), max_length=6)
    pending_constraint: bool = False


class FurnitureMemory(Input):
    requirements: FurnitureRequirements = FurnitureRequirements()
    basket: FurnitureBasket = FurnitureBasket()


class FurniturePlanIn(Input):
    """Same rectangles as the consultation CLI's --layout file, in millimetres."""

    room_mm: tuple[Millimetres, Millimetres]
    bed: Rectangle
    desk: Rectangle
    chair_space: Rectangle
    passage: Rectangle
    keep_clear: list[Rectangle] = Field(max_length=40)
    divider: Rectangle | None = None


class FurnitureMessageIn(Input):
    question: str = Field(strict=True, min_length=1, max_length=2000)
    memory: FurnitureMemory | None = None
    plan: FurniturePlanIn | None = None


class FurnitureSourceOut(BaseModel):
    title: str
    url: str | None = None
    text: str | None = None


class FurnitureAnswerOut(BaseModel):
    kind: Literal["quote", "policy", "consultation"] = Field(
        description="quote는 상품 DB 계산, policy는 판매 정책 문서, consultation은 상담 자료입니다."
    )
    text: str
    sources: list[FurnitureSourceOut]
    memory: FurnitureMemory
