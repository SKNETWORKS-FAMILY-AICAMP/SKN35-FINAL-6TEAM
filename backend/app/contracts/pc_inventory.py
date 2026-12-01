"""Wire models for PC catalog inventory management."""

from typing import Annotated

from pydantic import BaseModel, Field

from app.contracts.pc_consult import Input

MAX_PART_ID = 18_446_744_073_709_551_615
MAX_STOCK_QUANTITY = 4_294_967_295

PartId = Annotated[str, Field(strict=True, pattern=r"^[1-9][0-9]{0,19}$")]
type StockQuantity = Annotated[int, Field(strict=True, ge=0, le=MAX_STOCK_QUANTITY)]


class PcAdminLoginIn(Input):
    login_id: str = Field(strict=True, min_length=1, max_length=191)
    password: str = Field(
        strict=True,
        min_length=1,
        max_length=256,
        repr=False,
        json_schema_extra={"format": "password", "writeOnly": True},
    )


class PcAdminSessionOut(BaseModel):
    company_id: int
    company_name: str


class PcStockPart(BaseModel):
    part_id: PartId
    name: str
    stock_quantity: StockQuantity | None


class PcStockPage(BaseModel):
    items: list[PcStockPart]
    next_after: PartId | None


class PcStockUpdate(Input):
    stock_quantity: StockQuantity
    expected_stock_quantity: StockQuantity | None
