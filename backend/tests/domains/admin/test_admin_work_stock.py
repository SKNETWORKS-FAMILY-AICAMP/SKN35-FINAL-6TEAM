import pytest

from app.admin.work import stock


def change(part_id, before, n):
    return {"part_id": part_id, "delta": -n, "before": before, "after": before - n}


def test_same_source_deducts_once(db):
    stock.register(db, 101, safety_stock=2, order_qty=5, initial=10)
    assert stock.apply_sale(db, "quote:1", [change(101, 10, 3)], run_id=None) == 1
    assert stock.apply_sale(db, "quote:1", [change(101, 10, 3)], run_id=None) == 0
    assert stock.on_hand(db, 101) == 7


@pytest.mark.parametrize(
    "bad, word",
    [
        (change(102, 1, 2), "shortage"),
        (change(999, 5, 1), "unregistered"),
        (change(102, 8, 1), "stale"),
    ],
)
def test_one_bad_line_writes_nothing(db, bad, word):
    stock.register(db, 101, 2, 5, 10)
    stock.register(db, 102, 2, 5, 1)
    with pytest.raises(stock.StockError, match=word):
        stock.apply_sale(db, "quote:2", [change(101, 10, 1), bad], run_id=None)
    assert stock.on_hand(db, 101) == 10


def test_registering_again_keeps_the_first_numbers(db):
    stock.register(db, 101, 2, 5, 10)
    stock.register(db, 101, 9, 9, 99)
    assert stock.on_hand(db, 101) == 10
    assert stock.on_hand(db, 404) is None


def test_duplicate_lines_are_summed_and_zero_is_refused():
    assert stock.quantities_from_items(
        [{"part_id": 1, "quantity": 2}, {"part_id": 1, "quantity": 3}]
    ) == {1: 5}
    with pytest.raises(stock.StockError, match="quantity"):
        stock.quantities_from_items([{"part_id": 1, "quantity": 0}])
