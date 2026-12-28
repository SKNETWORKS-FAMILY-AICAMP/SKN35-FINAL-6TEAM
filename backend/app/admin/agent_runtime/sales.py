"""판매 역할: 구매 요청 기록·신상품 목표·판매 통계·수요 기준선.

``AgentRuntime``이 이 클래스를 물려받는다. ``self.db``(저장소)·``self._task`` 등은 실행기 쪽에 있다.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import ClassVar

from .common import (
    ALLOWED_DOMAINS,
    DomainEvent,
    RuntimeErrorCode,
    _aware,
    _positive_int,
    _required_text,
    _utc,
)


class SalesRole:
    """판매 역할: 구매 요청 기록·신상품 목표·판매 통계·수요 기준선."""

    EVENTS: ClassVar[dict[str, str]] = {
        "sale.recorded": "_sale",
        "sales.new_product": "_new_product",
        "sales.review_product": "_review_product",
    }

    def _sale(self, event: DomainEvent) -> dict:
        p = event.payload
        # R2의 판매 집계 사건은 구매 요청이다. 결제 매출이나 재고 차감을 암시하지 않는다.
        if p.get("source_status", "PURCHASE_REQUESTED") != "PURCHASE_REQUESTED":
            raise RuntimeErrorCode("sale.recorded는 구매 요청 상태만 집계합니다.")
        order = _required_text(p, "order_ref")
        customer = _required_text(p, "customer_ref")
        lines = p.get("items")
        if not isinstance(lines, list) or not lines:
            raise RuntimeErrorCode("items가 필요합니다.")
        total = 0
        for item in lines:
            if not isinstance(item, dict):
                raise RuntimeErrorCode("items의 각 줄은 객체여야 합니다.")
            product = _required_text(item, "product_ref")
            qty = _positive_int(item, "quantity")
            amount = item.get("amount")
            if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
                raise RuntimeErrorCode("amount가 올바르지 않습니다.")
            self.db.execute(
                "INSERT INTO sales VALUES (?,?,?,?,?,?,?,?)",
                (
                    event.storefront,
                    event.company_id,
                    order,
                    customer,
                    product,
                    qty,
                    amount,
                    _utc(event.occurred_at),
                ),
            )
            total += amount
        task = self._task(
            event,
            "sales",
            "sale.recorded",
            {
                "order_ref": order,
                "requested_amount": total,
                "items": len(lines),
                "sale_stage": "PURCHASE_REQUESTED",
                "stock_changed": False,
            },
        )
        return {
            **task,
            "order_ref": order,
            "requested_amount": total,
            "sale_stage": "PURCHASE_REQUESTED",
            "stock_changed": False,
        }

    def _new_product(self, event: DomainEvent) -> dict:
        p = event.payload
        product = _required_text(p, "product_ref")
        proposed = _positive_int(p, "proposed_target")
        row = self.db.execute(
            "INSERT INTO new_products(storefront,company_id,product_ref,launched_at) VALUES (?,?,?,?)",
            (event.storefront, event.company_id, product, _utc(event.occurred_at)),
        )
        task = self._task(
            event,
            "sales",
            "sales.new_product",
            {
                "product_ref": product,
                "proposed_target": proposed,
                "launch_id": row.lastrowid,
            },
            approval="NEW_PRODUCT_TARGET",
        )
        self.db.execute(
            "UPDATE new_products SET target_approval_id=? WHERE storefront=? AND company_id=? AND product_ref=?",
            (task["approval_id"], event.storefront, event.company_id, product),
        )
        return task

    def _review_product(self, event: DomainEvent) -> dict:
        product = _required_text(event.payload, "product_ref")
        row = self.db.execute(
            "SELECT launched_at,target_quantity FROM new_products WHERE storefront=? AND company_id=? AND product_ref=?",
            (event.storefront, event.company_id, product),
        ).fetchone()
        if not row:
            raise RuntimeErrorCode("등록된 신상품이 아닙니다.")
        launch = datetime.fromisoformat(row["launched_at"])
        at = datetime.fromisoformat(_utc(event.occurred_at))
        if at < launch or at >= launch + timedelta(days=30):
            return self._task(event, "sales", "sales.review_expired", {"product_ref": product})
        sold = self.db.execute(
            "SELECT COALESCE(SUM(quantity),0) FROM sales WHERE storefront=? AND company_id=? AND product_ref=? AND occurred_at>=?",
            (event.storefront, event.company_id, product, row["launched_at"]),
        ).fetchone()[0]
        target = row["target_quantity"]
        if target is None:
            return self._task(
                event,
                "sales",
                "sales.target_pending",
                {"product_ref": product, "sold": sold},
            )
        elapsed = max(1, (at - launch).days + 1)
        expected = target * elapsed / 30
        status = "BELOW_TARGET" if sold < expected else "ON_TRACK"
        return self._task(
            event,
            "sales",
            "sales.review_product",
            {
                "product_ref": product,
                "sold": sold,
                "target": target,
                "elapsed_days": elapsed,
                "status": status,
            },
            approval="NEW_PRODUCT_ACTION" if status == "BELOW_TARGET" else None,
        )

    def sales_stats(self, storefront: str, company_id: int, *, from_at: str, to_at: str) -> dict:
        _aware(from_at, "from_at")
        _aware(to_at, "to_at")
        if storefront not in ALLOWED_DOMAINS or company_id <= 0 or _utc(from_at) >= _utc(to_at):
            raise RuntimeErrorCode("기간 또는 회사 범위가 올바르지 않습니다.")
        row = self.db.execute(
            """SELECT COUNT(DISTINCT order_ref),COALESCE(SUM(quantity),0),COALESCE(SUM(amount),0)
               FROM sales WHERE storefront=? AND company_id=? AND occurred_at>=? AND occurred_at<?""",
            (storefront, company_id, _utc(from_at), _utc(to_at)),
        ).fetchone()
        return {
            "orders": row[0],
            "units": row[1],
            "amount": row[2],
            "metric_kind": "PURCHASE_REQUESTS",
            "purchase_requests": row[0],
            "requested_amount": row[2],
            "from_at": from_at,
            "to_at": to_at,
        }

    def demand_baseline(
        self,
        storefront: str,
        company_id: int,
        product_ref: str,
        *,
        at: str,
        days: int = 7,
    ) -> dict:
        """구매 요청의 단순 이동평균이다. 결제 수요나 학습 모델로 표시하지 않는다."""
        if storefront not in ALLOWED_DOMAINS or company_id <= 0 or days < 2 or days > 90:
            raise RuntimeErrorCode("예측 입력이 올바르지 않습니다.")
        end = _aware(at, "at").astimezone(UTC)
        start = end - timedelta(days=days)
        rows = self.db.execute(
            "SELECT quantity FROM sales WHERE storefront=? AND company_id=? AND product_ref=? AND occurred_at>=? AND occurred_at<?",
            (
                storefront,
                company_id,
                product_ref,
                start.isoformat(timespec="seconds"),
                end.isoformat(timespec="seconds"),
            ),
        ).fetchall()
        if not rows:
            return {
                "product_ref": product_ref,
                "status": "INSUFFICIENT_DATA",
                "source_metric": "PURCHASE_REQUESTS",
                "predicted_daily_units": None,
            }
        return {
            "product_ref": product_ref,
            "status": "BASELINE",
            "source_metric": "PURCHASE_REQUESTS",
            "predicted_daily_units": round(sum(r[0] for r in rows) / days, 3),
            "window_days": days,
            "observed_orders": len(rows),
        }
