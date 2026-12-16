"""Validation at the administrator inventory wire boundary."""

import pytest
from pydantic import ValidationError

from app.contracts.pc_inventory import MAX_PART_ID, MAX_STOCK_QUANTITY, PcStockPart, PcStockUpdate


@pytest.mark.parametrize("field", ["stock_quantity", "expected_stock_quantity"])
@pytest.mark.parametrize("invalid", ["30", 30.0, True, -1, MAX_STOCK_QUANTITY + 1])
def test_inventory_quantities_reject_coercion_and_out_of_range_values(field, invalid):
    values = {"stock_quantity": 30, "expected_stock_quantity": 0, field: invalid}
    with pytest.raises(ValidationError) as error:
        PcStockUpdate.model_validate(values)
    assert error.value.errors()[0]["loc"] == (field,)


def test_stock_update_requires_an_expected_quantity_and_accepts_unconfirmed_stock():
    with pytest.raises(ValidationError) as error:
        PcStockUpdate(stock_quantity=0)
    assert error.value.errors()[0]["loc"] == ("expected_stock_quantity",)
    assert PcStockUpdate(stock_quantity=0, expected_stock_quantity=None).model_dump() == {
        "stock_quantity": 0,
        "expected_stock_quantity": None,
    }
    assert (
        PcStockUpdate(stock_quantity=MAX_STOCK_QUANTITY, expected_stock_quantity=0).stock_quantity
        == MAX_STOCK_QUANTITY
    )


@pytest.mark.parametrize("invalid", [1, "0", "001", "1.0", "１", "1\n", "1" * 21])
def test_inventory_part_id_is_a_canonical_positive_decimal_string(invalid):
    with pytest.raises(ValidationError) as error:
        PcStockPart(part_id=invalid, name="테스트 부품", stock_quantity=None)
    assert error.value.errors()[0]["loc"] == ("part_id",)


def test_inventory_part_id_preserves_unsigned_bigint_precision():
    part_id = str(MAX_PART_ID)
    part = PcStockPart(part_id=part_id, name="테스트 부품", stock_quantity=None)
    assert part.model_dump(mode="json")["part_id"] == part_id
