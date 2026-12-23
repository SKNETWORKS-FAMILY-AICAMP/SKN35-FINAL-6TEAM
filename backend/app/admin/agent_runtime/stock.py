"""재고 역할: 팀 재고 읽기·부족 점검·발주 초안·서류 추출 확인.

2026-12-18 사용자 정리: 고객 쪽이 구매할 때 팀 재고를 직접 줄인다(PC
``inventory.deduct_purchase_stock``, 가구 ``catalog_items.stock``). 그래서 이 역할은
재고를 더하거나 빼지 않고 팀 재고 숫자를 **읽기만** 한다. 자체 입출고 장부는 없앴다.

``AgentRuntime``이 이 클래스를 물려받는다. ``self.stock_reader``·``self._task``는 실행기 쪽에 있다.
"""

from __future__ import annotations

from typing import Any, ClassVar, Protocol

from .common import (
    DomainEvent,
    RuntimeErrorCode,
    _positive_int,
    _required_text,
)


class TeamStockReader(Protocol):
    """팀 재고 숫자를 서버 자격으로 읽는 구현. 없는 상품·미입력 재고는 None."""

    def on_hand(self, storefront: str, company_id: int, product_ref: str) -> int | None: ...


class MySQLTeamStock:
    """팀 MySQL 재고 표를 읽기만 한다 (SELECT만, 쓰기 없음).

    - PC: ``dev_database.parts.stock_quantity`` (부품표는 회사 칸이 없는 공용 목록)
    - 가구: ``buildwise_interior.catalog_items.stock`` (회사 칸으로 범위를 자름)
    ``product_ref``는 PC ``part_id``, 가구 ``catalog_item_id`` 숫자다.
    """

    def __init__(self, connection: Any):
        self.connection = connection

    def on_hand(self, storefront: str, company_id: int, product_ref: str) -> int | None:
        if not product_ref.isdigit():
            raise RuntimeErrorCode("상품 번호는 숫자여야 합니다.")
        if storefront == "pc":
            sql = "SELECT stock_quantity FROM dev_database.parts WHERE part_id=%s"
            params: tuple = (int(product_ref),)
        elif storefront == "interior":
            sql = (
                "SELECT stock FROM buildwise_interior.catalog_items "
                "WHERE company_id=%s AND catalog_item_id=%s"
            )
            params = (company_id, int(product_ref))
        else:
            raise RuntimeErrorCode("지원하지 않는 도메인입니다.")
        cursor = self.connection.cursor()
        try:
            cursor.execute(sql, params)
            row = cursor.fetchone()
        finally:
            cursor.close()
        if row is None:
            return None
        value = row[0] if not isinstance(row, dict) else next(iter(row.values()))
        return None if value is None else int(value)


class StockRole:
    """재고 역할: 팀 재고 읽기·부족 점검·발주 초안·서류 추출 확인."""

    EVENTS: ClassVar[dict[str, str]] = {
        "stock.check": "_stock_check",
        "stock.paper_extracted": "_paper_extracted",
    }

    def stock_on_hand(self, storefront: str, company_id: int, product_ref: str) -> int:
        """팀 재고 숫자. 읽기 연결이 없거나 팀에 없는 상품이면 멈춘다(0으로 짐작하지 않음)."""
        if self.stock_reader is None:
            raise RuntimeErrorCode("팀 재고 읽기 연결이 없습니다.")
        value = self.stock_reader.on_hand(storefront, company_id, product_ref)
        if value is None:
            raise RuntimeErrorCode("팀 재고에 없는 상품이거나 재고가 입력되지 않았습니다.")
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise RuntimeErrorCode("팀 재고 숫자가 올바르지 않습니다.")
        return value

    def _stock_check(self, event: DomainEvent) -> dict:
        p = event.payload
        product = _required_text(p, "product_ref")
        minimum = _positive_int(p, "safety_stock")
        reorder = _positive_int(p, "reorder_quantity")
        on_hand = self.stock_on_hand(event.storefront, event.company_id, product)
        if on_hand >= minimum:
            return self._task(
                event, "stock", "stock.ok", {"product_ref": product, "on_hand": on_hand}
            )
        task = self._task(
            event,
            "stock",
            "stock.reorder_draft",
            {"product_ref": product, "on_hand": on_hand, "reorder_quantity": reorder},
            approval="PURCHASE_ORDER",
        )
        return {**task, "on_hand": on_hand, "reorder_quantity": reorder}

    def _paper_extracted(self, event: DomainEvent) -> dict:
        p = event.payload
        document = _required_text(p, "document_ref")
        fields = p.get("fields")
        if not isinstance(fields, dict):
            raise RuntimeErrorCode("추출 필드가 필요합니다.")
        items = fields.get("items")
        if not isinstance(items, list) or not items:
            raise RuntimeErrorCode("품목 확인이 필요합니다.")
        calculated = 0
        for item in items:
            _required_text(item, "product_ref")
            calculated += _positive_int(item, "quantity") * _positive_int(item, "unit_price")
        stated = fields.get("total")
        if isinstance(stated, bool) or not isinstance(stated, int) or stated != calculated:
            raise RuntimeErrorCode("서류 합계가 품목 합계와 다릅니다.")
        return self._task(
            event,
            "stock",
            "stock.paper_extracted",
            {
                "document_ref": document,
                "fields": fields,
                "verified_sum": calculated,
                "draft_only": True,
            },
            approval="PAPER_VALUES",
        )
