"""Wire models for the shop administrator's operations screens."""

from datetime import datetime

from pydantic import BaseModel


class ValueCount(BaseModel):
    value: str | None
    count: int


class CatalogCategoryHealth(BaseModel):
    category: str
    total: int
    priced: int
    stock_known: int
    in_stock: int
    with_image: int
    reviewed: int


class CatalogHealthOut(BaseModel):
    """Coverage of the connected catalog. Every number is counted from the shared DB."""

    checked_at: datetime
    source: str
    total: int
    categories: list[CatalogCategoryHealth]
    price_status: list[ValueCount]
    data_status: list[ValueCount]
    price_basis: list[ValueCount]
    revisions: list[ValueCount]
    fx_date_min: str | None
    fx_date_max: str | None
    compatibility: list[ValueCount]
