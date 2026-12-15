"""Immutable buyer consent and quote lines, committed together under the customer's session lock."""

import json
from contextlib import closing
from datetime import UTC, datetime

from app.contracts import pc_consult as c
from app.db.connection import get_pooled_connection
from app.db.reference_quotes import ReferenceQuoteConflict, effective_policy, price_quote
from app.domains.hardware.pc_consultation.inventory import deduct_purchase_stock
from app.recorder.privacy import mask_tree


def history(company_id: int, customer_id: int, *, offset: int, limit: int):
    with closing(get_pooled_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT q.consent_snapshot FROM reference_quotes q JOIN consultation_sessions s"
            " ON s.company_id=q.company_id AND s.session_id=q.session_id"
            " WHERE q.company_id=%s AND s.customer_id=%s AND q.consent_snapshot IS NOT NULL"
            " ORDER BY q.created_at DESC, q.quote_id DESC LIMIT %s OFFSET %s",
            (company_id, customer_id, limit, offset),
        )
        return [c.PurchaseOut.model_validate_json(row[0]) for row in cursor.fetchall()]


def existing(log, quote_id):
    with closing(get_pooled_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT q.consent_snapshot FROM reference_quotes q JOIN consultation_sessions s"
            " ON s.company_id=q.company_id AND s.session_id=q.session_id"
            " WHERE q.company_id=%s AND s.customer_id=%s AND q.session_id=%s AND q.quote_id=%s"
            " AND q.consent_snapshot IS NOT NULL",
            (log.company_id, log.customer_id, log.id, quote_id),
        )
        row = cursor.fetchone()
        return c.PurchaseOut.model_validate_json(row[0]) if row else None


def save(log, draft, original, run_id, *, preferences):
    with closing(get_pooled_connection()) as connection, connection.cursor(dictionary=True) as cur:
        cur.execute(
            "SELECT session_id FROM consultation_sessions WHERE company_id=%s AND session_id=%s"
            " AND customer_id=%s FOR UPDATE",
            (log.company_id, log.id, log.customer_id),
        )
        if not cur.fetchone():
            raise ReferenceQuoteConflict("구매자의 상담 기록을 확인할 수 없습니다.")
        # The session lock serializes retries. Locking a missing quote also locks other inserts.
        cur.execute(
            "SELECT consent_snapshot FROM reference_quotes WHERE company_id=%s AND session_id=%s"
            " AND quote_id=%s",
            (log.company_id, log.id, draft.quote_id),
        )
        if row := cur.fetchone():
            if not row["consent_snapshot"]:
                raise ReferenceQuoteConflict(
                    "이 견적은 이전 상담에서 저장됐습니다. 새 견적을 확인해 주세요."
                )
            return c.PurchaseOut.model_validate_json(row["consent_snapshot"])

        total = sum(line.unit_price * line.quantity for line in draft.items)
        if not draft.items or total != draft.total_amount:
            raise ReferenceQuoteConflict("품목 합계가 승인한 견적과 다릅니다.")
        try:
            policy = effective_policy(cur, log.company_id, draft.created_at)
            pricing = price_quote(policy, total) if policy else None
        except ValueError as exc:
            raise ReferenceQuoteConflict("적용할 판매 정책과 금액을 확인할 수 없습니다.") from exc
        if pricing and any(pricing.fee_breakdown().values()):
            raise ReferenceQuoteConflict("판매 정책의 요금이 견적에 반영되지 않았습니다.")
        now = datetime.now(UTC)
        survey = mask_tree(original.survey.model_dump(mode="json"))
        configuration = dict(survey["owned"]) if survey["mode"] == "replacement" else {}
        for item in draft.items:
            # Case fans are separate quote lines with the cooler category.
            if original.selected.get(item.category) == item.part_id:
                configuration[item.category] = {
                    "category": item.category,
                    "part_id": item.part_id,
                    "name": item.part_name_snapshot,
                }
        snapshot = {
            **draft.model_dump(mode="json"),
            "customer_id": log.customer_id,
            "agreed_at": now.isoformat(),
            "run_id": run_id,
            "survey": survey,
            "preferences": mask_tree(preferences),
            "cooling": original.cooling.model_dump(mode="json") if original.cooling else None,
            "configuration": configuration,
            "fees_applied": False,
        }
        receipt = c.PurchaseOut.model_validate(snapshot)
        deduct_purchase_stock(cur, log.company_id, draft.items)
        cur.execute(
            "INSERT INTO reference_quotes (company_id,session_id,requirement_version,quote_id,"
            "quote_version,policy_id,status,currency,subtotal,total_amount,fee_breakdown,"
            "policy_snapshot,created_at,consent_snapshot)"
            " VALUES (%s,%s,%s,%s,%s,%s,'CONFIRMED','KRW',%s,%s,%s,%s,%s,%s)",
            (
                log.company_id,
                log.id,
                log.current_requirement_version,
                draft.quote_id,
                draft.version,
                policy.policy_id if policy else None,
                total,
                total,
                json.dumps(pricing.fee_breakdown() if pricing else {}),
                json.dumps(policy.snapshot() if policy else {}),
                now.replace(tzinfo=None),
                json.dumps(snapshot, ensure_ascii=False),
            ),
        )
        cur.executemany(
            "INSERT INTO reference_quote_items (company_id,quote_id,source_ref,name_snapshot,"
            "quantity,unit_price) VALUES (%s,%s,%s,%s,%s,%s)",
            [
                (
                    log.company_id,
                    draft.quote_id,
                    item.source_key,
                    item.part_name_snapshot,
                    item.quantity,
                    item.unit_price,
                )
                for item in draft.items
            ],
        )
        cur.execute(
            "UPDATE consultation_sessions SET status='quote_confirmed'"
            " WHERE company_id=%s AND session_id=%s AND customer_id=%s",
            (log.company_id, log.id, log.customer_id),
        )
        connection.commit()
        return receipt
