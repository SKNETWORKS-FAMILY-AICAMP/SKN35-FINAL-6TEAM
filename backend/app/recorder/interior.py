"""Customer-owned furniture conversations and simulated purchase receipts."""

import json
import logging
from contextlib import closing
from datetime import UTC, datetime

from fastapi import HTTPException
from mysql.connector import Error as MySQLError

from app.contracts import interior_consult as c
from app.db.connection import get_pooled_connection
from app.db.reference_quotes import effective_policy, price_quote
from app.domains.interior.consultation import quote_catalog
from app.domains.interior.consultation.followup import QuoteHistory
from app.domains.interior.consultation.quote_dialogue import update_desk_preferences, update_owned
from app.recorder.privacy import mask, mask_tree
from app.recorder.writer import open_system_failure

log = logging.getLogger(__name__)


def _session(cur, customer, session_id):
    params = (customer.company_id, str(session_id), customer.account_id)
    cur.execute(
        "INSERT INTO buildwise_interior.consultation_sessions (company_id,session_id,customer_id)"
        " VALUES (%s,%s,%s) ON DUPLICATE KEY UPDATE session_id=consultation_sessions.session_id",
        params,
    )
    cur.execute(
        "SELECT requirements,status FROM buildwise_interior.consultation_sessions"
        " WHERE company_id=%s AND session_id=%s AND customer_id=%s FOR UPDATE",
        params,
    )
    session = cur.fetchone()
    if session is None:
        raise HTTPException(404, "상담을 찾을 수 없습니다.")
    status = session["status"] if isinstance(session, dict) else session[1]
    if status == "completed":
        raise HTTPException(409, "끝낸 상담입니다. 새 상담을 시작해 주세요.")
    return session


def complete(customer, session_id):
    """Close an open consultation. A confirmed quote keeps its own status."""
    scope = (customer.company_id, str(session_id), customer.account_id)
    owned = " WHERE company_id=%s AND session_id=%s AND customer_id=%s"
    with closing(get_pooled_connection()) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE buildwise_interior.consultation_sessions SET status='completed'"
            + owned
            + " AND status='active'",
            scope,
        )
        if not cur.rowcount:
            cur.execute("SELECT 1 FROM buildwise_interior.consultation_sessions" + owned, scope)
            if cur.fetchone() is None:
                raise HTTPException(404, "상담을 찾을 수 없습니다.")
        conn.commit()


def _record_failure(customer, turn):
    company, session, _ = turn
    try:
        with closing(get_pooled_connection()) as conn, conn.cursor() as cur:
            # 세션을 잠그고 소유권을 재확인한다. 동시에 요청한 답변이 이미 저장됐으면 제외한다.
            cur.execute(
                "SELECT 1 FROM buildwise_interior.consultation_sessions"
                " WHERE company_id=%s AND session_id=%s AND customer_id=%s FOR UPDATE",
                (company, session, customer.account_id),
            )
            if cur.fetchone() is None:
                return
            cur.execute(
                "SELECT 1 FROM buildwise_interior.consultation_messages"
                " WHERE company_id=%s AND session_id=%s AND turn_id=%s AND role='assistant'",
                turn,
            )
            if cur.fetchone() is None:
                open_system_failure(
                    cur, company, session, "가구 상담 답변 생성 실패", interior=True
                )
            conn.commit()
    except (MySQLError, OSError, ValueError) as failure:
        log.warning("가구 상담 오류 접수 실패 (%s)", type(failure).__name__)


def record(customer, body, respond):
    scope = (customer.company_id, str(body.session_id))
    turn = (*scope, str(body.turn_id))
    question = mask(body.question.strip())
    with closing(get_pooled_connection()) as conn, conn.cursor() as cur:
        _session(cur, customer, body.session_id)
        cur.execute(
            "SELECT role,content,reply_metadata FROM buildwise_interior.consultation_messages"
            " WHERE company_id=%s AND session_id=%s AND turn_id=%s ORDER BY message_id",
            turn,
        )
        rows = cur.fetchall()
        if rows and rows[0][1] != question:
            raise HTTPException(409, "다른 질문에 사용한 대화 번호입니다.")
        if len(rows) == 2:
            return c.FurnitureAnswerOut(text=rows[1][1], **json.loads(rows[1][2]))
        if not rows:
            cur.execute(
                "SELECT COUNT(*) FROM buildwise_interior.consultation_messages"
                " WHERE company_id=%s AND session_id=%s AND role='user'",
                scope,
            )
            if cur.fetchone()[0] >= 100:
                raise HTTPException(
                    429, "이 상담의 대화 한도에 도달했습니다. 새 상담을 시작해 주세요."
                )
            cur.execute(
                "INSERT INTO buildwise_interior.consultation_messages"
                " (company_id,session_id,turn_id,channel,role,content)"
                " VALUES (%s,%s,%s,'text','user',%s)",
                (*turn, question),
            )
        # Only completed earlier turns from this customer-owned session can inform a reply.
        cur.execute(
            "SELECT u.content,a.content,a.reply_metadata,u.message_id FROM buildwise_interior.consultation_messages u"
            " JOIN buildwise_interior.consultation_messages a USING(company_id,session_id,turn_id)"
            " WHERE u.company_id=%s AND u.session_id=%s AND u.role='user' AND a.role='assistant'"
            " AND u.message_id < (SELECT message_id FROM buildwise_interior.consultation_messages"
            " WHERE company_id=%s AND session_id=%s AND turn_id=%s AND role='user')"
            " ORDER BY u.message_id DESC LIMIT 100",
            (*scope, *turn),
        )
        completed = cur.fetchall()
        history = [
            {"role": role, "content": text[:1200]}
            for question_text, answer_text, _, _ in reversed(completed[:12])
            for role, text in (("user", question_text), ("assistant", answer_text))
        ]
        memory = next(
            (
                value
                for _, _, meta, _ in completed
                if meta and (value := json.loads(meta).get("memory"))
            ),
            None,
        )
        # Old transcripts have no private snapshot. Recover explicit customer statements
        # across the session, including turns outside the model's recent-message window.
        snapshot = json.loads(completed[0][2] or "{}").get("quote_context") if completed else None
        if snapshot is None:
            owned = []
            for old_question, _, _, _ in reversed(completed):
                owned = update_owned(owned, old_question)
            snapshot = {"owned": owned, "offered": {}}
        if "desk_preferences" not in snapshot:
            preferences = {}
            for old_question, _, _, _ in reversed(completed):
                preferences = update_desk_preferences(preferences, old_question)
            snapshot["desk_preferences"] = preferences
        history = QuoteHistory(history, snapshot)
        conn.commit()
    # Keep the question even if the answer engine is unavailable. Release the DB lock during search.
    try:
        answer = respond(history, c.FurnitureMemory.model_validate(memory) if memory else None)
    except Exception as error:
        if not isinstance(error, HTTPException) or error.status_code >= 500:
            _record_failure(customer, turn)
        raise
    metadata = mask_tree(answer.model_dump(mode="json", exclude={"text"}))
    metadata["quote_context"] = history.snapshot
    with closing(get_pooled_connection()) as conn, conn.cursor() as cur:
        _session(cur, customer, body.session_id)
        # An overlapping request must not publish a snapshot built on stale input.
        cur.execute(
            "SELECT u.turn_id,u.message_id FROM buildwise_interior.consultation_messages u"
            " JOIN buildwise_interior.consultation_messages a USING(company_id,session_id,turn_id)"
            " WHERE u.company_id=%s AND u.session_id=%s AND u.role='user' AND a.role='assistant'"
            " ORDER BY u.message_id DESC LIMIT 1",
            scope,
        )
        latest = cur.fetchone()
        if (
            latest
            and str(latest[0]) != str(body.turn_id)
            and latest[1] != (completed[0][3] if completed else None)
        ):
            raise HTTPException(
                409, "다른 상담 답변이 먼저 완료됐습니다. 최신 대화에서 다시 요청해 주세요."
            )
        cur.execute(
            "INSERT INTO buildwise_interior.consultation_messages"
            " (company_id,session_id,turn_id,channel,role,content,reply_metadata)"
            " VALUES (%s,%s,%s,'text','assistant',%s,%s)"
            " ON DUPLICATE KEY UPDATE message_id=consultation_messages.message_id",
            (*turn, mask(answer.text), json.dumps(metadata)),
        )
        cur.execute(
            "SELECT content,reply_metadata FROM buildwise_interior.consultation_messages"
            " WHERE company_id=%s AND session_id=%s AND turn_id=%s AND role='assistant'",
            turn,
        )
        content, stored = cur.fetchone()
        conn.commit()
        return c.FurnitureAnswerOut(text=content, **json.loads(stored))


def transcript(customer, session_id):
    with closing(get_pooled_connection()) as conn, conn.cursor(dictionary=True) as cur:
        cur.execute(
            "SELECT m.message_id AS id,m.role,m.content,m.created_at,m.reply_metadata"
            " FROM buildwise_interior.consultation_messages m"
            " JOIN buildwise_interior.consultation_sessions s USING (company_id,session_id)"
            " WHERE s.company_id=%s AND s.customer_id=%s AND s.session_id=%s"
            " ORDER BY m.message_id",
            (customer.company_id, customer.account_id, str(session_id)),
        )
        messages = []
        memory = None
        for row in cur.fetchall():
            meta = json.loads(row.pop("reply_metadata") or "{}")
            messages.append(c.FurnitureChatRow(**row, sources=meta.get("sources", [])))
            if "memory" in meta:
                memory = meta["memory"]
        return c.FurnitureTranscript(messages=messages, memory=memory)


def _quote_items(cur, customer, body, *, purchasing=False):
    marks = ",".join(["%s"] * len(body.items))
    # Concurrent buyers must not both acquire a shared lock and then try to upgrade it.
    lock = "FOR UPDATE" if purchasing else "FOR SHARE"
    cur.execute(
        "SELECT sku,name,price,stock,category,specs->>'$.product_type' AS product_type"
        " FROM buildwise_interior.catalog_items WHERE company_id=%s"
        f" AND sku IN ({marks}) ORDER BY sku {lock}",
        (customer.company_id, *(i.sku for i in body.items)),
    )
    products = {row["sku"]: row for row in cur.fetchall()}
    lines = []
    for item in body.items:
        row = products.get(item.sku)
        if (
            not row
            or row["price"] != item.unit_price
            or row["stock"] < item.quantity
            or row["category"] not in (item.role, quote_catalog._CATEGORIES[item.role])
            or not quote_catalog._is_requested_item(
                item.role, row["category"], (row["product_type"] or "").casefold()
            )
        ):
            raise HTTPException(409, "상품 가격이나 재고가 변경됐습니다. 상품을 다시 골라 주세요.")
        lines.append(c.FurniturePurchaseItem(**item.model_dump(), name=row["name"]))
    total = sum(i.unit_price * i.quantity for i in lines)
    if total > 9_999_999_999_999:
        raise HTTPException(422, "견적 금액이 저장 범위를 초과합니다.")
    return lines, total


def _approval(body, lines):
    return {**body.model_dump(mode="json"), "items": [line.model_dump() for line in lines]}


def confirm(customer, body):
    with closing(get_pooled_connection()) as conn, conn.cursor(dictionary=True) as cur:
        _session(cur, customer, body.session_id)
        lines, _ = _quote_items(cur, customer, body)
        cur.execute(
            "UPDATE buildwise_interior.consultation_sessions SET requirements=JSON_SET("
            "COALESCE(requirements,JSON_OBJECT()),'$.approved_quote',CAST(%s AS JSON))"
            " WHERE company_id=%s AND session_id=%s AND customer_id=%s",
            (
                json.dumps(_approval(body, lines)),
                customer.company_id,
                str(body.session_id),
                customer.account_id,
            ),
        )
        conn.commit()
    return body.quote_id


def purchase(customer, body):
    scope = (customer.company_id, str(body.session_id))
    with closing(get_pooled_connection()) as conn, conn.cursor(dictionary=True) as cur:
        session = _session(cur, customer, body.session_id)
        # The session lock serializes retries without locking the gap for a new quote.
        cur.execute(
            "SELECT consent_snapshot FROM buildwise_interior.reference_quotes"
            " WHERE company_id=%s AND quote_id=%s AND session_id=%s",
            (customer.company_id, str(body.quote_id), str(body.session_id)),
        )
        if saved := cur.fetchone():
            if saved["consent_snapshot"]:
                receipt = c.FurniturePurchaseOut.model_validate_json(saved["consent_snapshot"])
                if receipt.room_mm == body.room_mm and [
                    (i.sku, i.role, i.unit_price, i.quantity) for i in receipt.items
                ] == [(i.sku, i.role, i.unit_price, i.quantity) for i in body.items]:
                    return receipt
            raise HTTPException(409, "이미 사용된 견적 번호입니다. 견적을 다시 확인해 주세요.")
        lines, total = _quote_items(cur, customer, body, purchasing=True)
        approved = json.loads(session["requirements"] or "{}").get("approved_quote")
        if approved != _approval(body, lines):
            raise HTTPException(409, "현재 구성과 금액으로 견적을 다시 확인해 주세요.")
        now = datetime.now(UTC)
        try:
            policy = effective_policy(cur, customer.company_id, now, interior=True)
            pricing = price_quote(policy, total) if policy else None
        except ValueError as error:
            raise HTTPException(409, "판매 정책의 금액을 확인해 주세요.") from error
        if pricing and any(pricing.fee_breakdown().values()):
            raise HTTPException(409, "판매 정책의 요금이 견적에 반영되지 않았습니다.")
        receipt = c.FurniturePurchaseOut(
            quote_id=body.quote_id,
            agreed_at=now,
            items=lines,
            room_mm=body.room_mm,
            total_amount=total,
        )
        cur.execute(
            "SELECT COALESCE(MAX(quote_version),0)+1 AS version FROM buildwise_interior.reference_quotes"
            " WHERE company_id=%s AND session_id=%s",
            scope,
        )
        version = cur.fetchone()["version"]
        marks = ",".join(["%s"] * len(lines))
        cur.execute(
            "UPDATE buildwise_interior.catalog_items SET stock=stock-1"
            f" WHERE company_id=%s AND sku IN ({marks}) AND stock>=1",
            (customer.company_id, *(line.sku for line in lines)),
        )
        if cur.rowcount != len(lines):
            raise HTTPException(409, "상품 재고가 부족합니다. 상품을 다시 골라 주세요.")
        cur.execute(
            "INSERT INTO buildwise_interior.reference_quotes (company_id,session_id,quote_id,"
            "quote_version,policy_id,status,currency,subtotal,total_amount,fee_breakdown,"
            "policy_snapshot,created_at,consent_snapshot)"
            " VALUES (%s,%s,%s,%s,%s,'CONFIRMED','KRW',%s,%s,%s,%s,%s,%s)",
            (
                *scope,
                str(body.quote_id),
                version,
                policy.policy_id if policy else None,
                total,
                total,
                json.dumps(pricing.fee_breakdown() if pricing else {}),
                json.dumps(policy.snapshot() if policy else {}),
                now.replace(tzinfo=None),
                receipt.model_dump_json(),
            ),
        )
        cur.executemany(
            "INSERT INTO buildwise_interior.reference_quote_items"
            " (company_id,quote_id,source_ref,name_snapshot,quantity,unit_price) VALUES (%s,%s,%s,%s,%s,%s)",
            [
                (customer.company_id, str(body.quote_id), i.sku, i.name, i.quantity, i.unit_price)
                for i in lines
            ],
        )
        cur.execute(
            "UPDATE buildwise_interior.consultation_sessions SET status='quote_confirmed'"
            " WHERE company_id=%s AND session_id=%s AND customer_id=%s",
            (*scope, customer.account_id),
        )
        conn.commit()
    return receipt


def history(customer, offset, limit):
    with closing(get_pooled_connection()) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT q.consent_snapshot FROM buildwise_interior.reference_quotes q"
            " JOIN buildwise_interior.consultation_sessions s USING(company_id,session_id)"
            " WHERE s.company_id=%s AND s.customer_id=%s AND q.consent_snapshot IS NOT NULL"
            " ORDER BY q.created_at DESC,q.quote_id DESC LIMIT %s OFFSET %s",
            (customer.company_id, customer.account_id, limit, offset),
        )
        return [c.FurniturePurchaseOut.model_validate_json(row[0]) for row in cur.fetchall()]
