"""Furniture products, customer conversations and simulated purchases."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.contracts.pc_consult import Input
from app.contracts.schemas import UtcDatetime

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
    session_id: UUID | None = None
    turn_id: UUID | None = None
    screen_reply: str | None = Field(default=None, min_length=1, max_length=8000)
    screen_note: str | None = Field(default=None, max_length=2000)
    question: str = Field(strict=True, min_length=1, max_length=2000)
    memory: FurnitureMemory | None = None
    plan: FurniturePlanIn | None = None

    @model_validator(mode="after")
    def check_recorded_turn(self):
        if (self.session_id is None) != (self.turn_id is None):
            raise ValueError("상담 번호와 대화 번호를 함께 보내 주세요.")
        if (self.screen_reply or self.screen_note) and self.session_id is None:
            raise ValueError("화면 답변에는 상담 번호가 필요합니다.")
        return self


class FurnitureSourceOut(BaseModel):
    title: str
    url: str | None = None
    text: str | None = None


class FurnitureAnswerOut(BaseModel):
    action: Literal["apply_recommended_build"] | None = None
    kind: Literal["quote", "policy", "consultation", "screen"] = Field(
        description="quote는 상품 DB 계산, policy는 판매 정책 문서, consultation은 상담 자료, screen은 화면에서 계산한 답입니다."
    )
    text: str
    sources: list[FurnitureSourceOut]
    memory: FurnitureMemory


class FurnitureChatRow(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    created_at: UtcDatetime
    sources: list[FurnitureSourceOut] = Field(default_factory=list)


class FurnitureTranscript(BaseModel):
    messages: list[FurnitureChatRow]
    memory: FurnitureMemory | None = None


class FurnitureSelection(Input):
    sku: str = Field(min_length=1, max_length=191)
    role: FurnitureRole
    unit_price: int = Field(strict=True, gt=0, le=9_999_999_999_999)
    # 같은 상품을 여러 개 살 때는 한 줄에 개수로 담는다. 예전 요청처럼 없으면 1개.
    quantity: int = Field(default=1, strict=True, ge=1, le=4)


class FurniturePurchaseIn(Input):
    session_id: UUID
    quote_id: UUID
    room_mm: tuple[Millimetres, Millimetres]
    items: list[FurnitureSelection] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def unique_products(self):
        if any(
            len({getattr(item, key) for item in self.items}) != len(self.items)
            for key in ("sku", "role")
        ):
            raise ValueError("같은 상품이나 종류를 두 번 담을 수 없습니다.")
        return self


class FurniturePurchaseItem(FurnitureSelection):
    name: str


class FurniturePurchaseOut(BaseModel):
    quote_id: UUID
    room_mm: tuple[Millimetres, Millimetres]
    agreed_at: UtcDatetime
    items: list[FurniturePurchaseItem]
    total_amount: int
