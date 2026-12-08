"""Furniture purchases carry a per-line quantity; old requests without it still mean one."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.contracts import interior_consult as c
from app.recorder import interior


def order(**item):
    return {
        "quote_id": str(uuid4()),
        "session_id": str(uuid4()),
        "room_mm": [3000, 4000],
        "items": [{"sku": "fixture", "role": "chair", "unit_price": 20000, **item}],
    }


class Cursor:
    """Answers the catalog lookup in `_quote_items` with one chair."""

    def __init__(self, stock):
        self.stock = stock

    def execute(self, *_args):
        pass

    def fetchall(self):
        return [
            {
                "sku": "fixture",
                "name": "테스트 의자",
                "price": 20000,
                "stock": self.stock,
                "category": "chair_stool_bench",
                "product_type": "Chair",
            }
        ]


CUSTOMER = SimpleNamespace(company_id=1)


def test_quantity_defaults_to_one_and_is_bounded():
    assert c.FurniturePurchaseIn.model_validate(order()).items[0].quantity == 1
    assert c.FurniturePurchaseIn.model_validate(order(quantity=4)).items[0].quantity == 4
    for bad in (0, 5, "2"):
        with pytest.raises(ValidationError):
            c.FurniturePurchaseIn.model_validate(order(quantity=bad))


def test_same_product_twice_is_one_line_with_quantity():
    data = order()
    with pytest.raises(ValidationError):
        c.FurniturePurchaseIn.model_validate({**data, "items": data["items"] * 2})


def test_total_and_stock_follow_quantity():
    body = c.FurniturePurchaseIn.model_validate(order(quantity=3))
    lines, total = interior._quote_items(Cursor(stock=3), CUSTOMER, body)
    assert total == 60000
    assert lines[0].quantity == 3 and lines[0].name == "테스트 의자"
    with pytest.raises(HTTPException) as short:
        interior._quote_items(Cursor(stock=2), CUSTOMER, body)
    assert short.value.status_code == 409


def test_old_receipt_without_quantity_reads_as_one():
    receipt = c.FurniturePurchaseOut.model_validate(
        {
            "quote_id": str(uuid4()),
            "room_mm": [3000, 4000],
            "agreed_at": "2026-12-08T10:00:00Z",
            "items": [{"sku": "fixture", "role": "bed", "unit_price": 1000, "name": "침대"}],
            "total_amount": 1000,
        }
    )
    assert receipt.items[0].quantity == 1
