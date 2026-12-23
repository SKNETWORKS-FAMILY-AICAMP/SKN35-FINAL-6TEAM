"""Exercise the furniture customer endpoints on one real, rolled-back MySQL transaction."""

import os
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import interior_consult
from app.db.accounts import CustomerIdentity
from app.db.connection import get_connection
from app.main import create_app
from app.recorder import interior

ROOT = "/api/interior-consult"
WRITE = {"X-Buildwise-Customer-Request": "1"}


def test_purchase_requires_customer_and_write_marker(monkeypatch):
    with TestClient(create_app()) as client:
        assert client.get(ROOT + "/purchases").status_code == 401
        assert client.get(ROOT + f"/sessions/{uuid4()}/messages").status_code == 401
        identity = CustomerIdentity(1, 1)
        monkeypatch.setattr(
            interior_consult,
            "session_from_cookie",
            lambda *a, **kw: SimpleNamespace(identity=identity),
        )
        data = {
            "quote_id": str(uuid4()),
            "session_id": str(uuid4()),
            "room_mm": [3000, 4000],
            "items": [{"sku": "test", "role": "bed", "unit_price": 1000}],
        }
        assert client.post(ROOT + "/purchases", json=data).status_code == 403
        assert (
            client.post(
                ROOT + "/purchases", headers=WRITE, json={**data, "items": data["items"] * 2}
            ).status_code
            == 422
        )


@pytest.mark.parametrize("updated, found, status", [(1, None, 204), (0, (1,), 204), (0, None, 404)])
def test_complete_closes_only_the_customers_open_consultation(monkeypatch, updated, found, status):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.rowcount = updated
    cursor.fetchone.return_value = found
    monkeypatch.setattr(interior, "get_pooled_connection", lambda: connection)
    monkeypatch.setattr(
        interior_consult,
        "session_from_cookie",
        lambda *a, **kw: SimpleNamespace(identity=CustomerIdentity(1, 2)),
    )
    sid = uuid4()
    with TestClient(create_app()) as client:
        path = f"{ROOT}/sessions/{sid}/complete"
        assert client.post(path).status_code == 403
        assert client.post(path, headers=WRITE).status_code == status
    update, params = cursor.execute.call_args_list[0].args
    assert "status='active'" in update and params == (1, str(sid), 2)


def test_completed_consultation_takes_no_more_writes():
    cursor = MagicMock()
    cursor.fetchone.return_value = (None, "completed")
    with pytest.raises(interior_consult.HTTPException) as denied:
        interior._session(cursor, CustomerIdentity(1, 2), uuid4())
    assert denied.value.status_code == 409


@pytest.mark.skipif(os.getenv("RUN_MYSQL_TESTS") != "1", reason="실제 DB 롤백 검증")
def test_transcript_and_checkout_are_owned_idempotent_and_catalog_priced(monkeypatch):
    cid = uuid4().int >> 68
    sid, qid, tid = (str(uuid4()) for _ in range(3))
    with closing(get_connection()) as db, db.cursor() as cur:
        assert not db.autocommit
        shared = SimpleNamespace(cursor=db.cursor, commit=Mock(), close=Mock())
        monkeypatch.setattr(interior, "get_pooled_connection", lambda: shared)
        try:
            cur.execute(
                "INSERT INTO buildwise_interior.companies (company_id,name) VALUES(%s,'rollback fixture')",
                (cid,),
            )
            buyers = []
            for _ in range(2):
                cur.execute(
                    "INSERT INTO buildwise_interior.accounts (company_id,role,login_id,password_hash) VALUES (%s,'customer',%s,'!')",
                    (cid, str(uuid4())),
                )
                buyers.append(CustomerIdentity(cid, cur.lastrowid))
            cur.execute(
                "INSERT INTO buildwise_interior.catalog_items (company_id,category,sku,name,price,stock,color,specs) VALUES (%s,'bed','fixture','테스트 침대',20000,2,'white',JSON_OBJECT())",
                (cid,),
            )
            cur.execute(
                "INSERT INTO buildwise_interior.catalog_items (company_id,category,sku,name,price,stock,color,specs) VALUES (%s,'desk','desk','테스트 책상',10000,3,'white',JSON_OBJECT())",
                (cid,),
            )
            customer = buyers[0]
            monkeypatch.setattr(
                interior_consult,
                "session_from_cookie",
                lambda *a, **kw: SimpleNamespace(identity=customer),
            )
            generated = []

            def answer(_company, body, question, history, stored):
                generated.append((question, history, stored))
                memory = stored or interior_consult.c.FurnitureMemory.model_validate(
                    {"requirements": {"room_mm": [3000, 4000]}, "basket": {"budget": 700_000}}
                )
                return interior_consult.c.FurnitureAnswerOut(
                    kind="consultation", text="테스트 모델 응답", sources=[], memory=memory
                )

            monkeypatch.setattr(interior_consult, "_answer", answer)
            with TestClient(create_app()) as client:
                path = ROOT + f"/sessions/{sid}/messages"
                turn = {
                    "session_id": sid,
                    "turn_id": tid,
                    "question": "방은 300×400cm이고 예산은 70만 원이에요.",
                }
                for _ in range(2):
                    assert client.post(ROOT + "/messages", headers=WRITE, json=turn).is_success
                assert [m["role"] for m in client.get(path).json()["messages"]] == [
                    "user",
                    "assistant",
                ]
                assert (
                    client.post(
                        ROOT + "/messages", headers=WRITE, json={**turn, "question": "다른 질문"}
                    ).status_code
                    == 409
                )
                failed_turn = {
                    **turn,
                    "question": "자료를 찾아줘",
                    "turn_id": str(uuid4()),
                    "screen_reply": None,
                }
                with monkeypatch.context() as m:

                    def invalid(*_args):
                        raise interior_consult.HTTPException(422, "입력값을 확인해 주세요.")

                    def unavailable(*_args):
                        raise interior_consult.HTTPException(503, "자료를 연결할 수 없습니다.")

                    m.setattr(interior_consult, "_answer", invalid)
                    response = client.post(ROOT + "/messages", headers=WRITE, json=failed_turn)
                    assert response.status_code == 422
                    cur.execute(
                        "SELECT COUNT(*) FROM buildwise_interior.issues"
                        " WHERE company_id=%s AND session_id=%s",
                        (cid, sid),
                    )
                    assert cur.fetchone()[0] == 0
                    m.setattr(interior_consult, "_answer", unavailable)
                    for _ in range(2):
                        assert (
                            client.post(
                                ROOT + "/messages", headers=WRITE, json=failed_turn
                            ).status_code
                            == 503
                        )
                    cur.execute(
                        "SELECT kind,status,reason FROM buildwise_interior.issues"
                        " WHERE company_id=%s AND session_id=%s",
                        (cid, sid),
                    )
                    assert cur.fetchall() == [
                        ("system_failure", "received", "가구 상담 답변 생성 실패")
                    ]
                    cur.execute(
                        "UPDATE buildwise_interior.issues SET status='done'"
                        " WHERE company_id=%s AND session_id=%s",
                        (cid, sid),
                    )
                    retry = {**failed_turn, "turn_id": str(uuid4())}
                    assert (
                        client.post(ROOT + "/messages", headers=WRITE, json=retry).status_code
                        == 503
                    )
                    cur.execute(
                        "SELECT status FROM buildwise_interior.issues"
                        " WHERE company_id=%s AND session_id=%s ORDER BY issue_id",
                        (cid, sid),
                    )
                    assert cur.fetchall() == [("done",), ("received",)]
                assert client.get(path).json()["messages"][-1]["content"] == "자료를 찾아줘"
                assert len(generated) == 1
                assert client.post(
                    ROOT + "/messages",
                    headers=WRITE,
                    json={**turn, "turn_id": str(uuid4()), "question": "창가를 비우려면요?"},
                ).is_success
                _, history, previous = generated[-1]
                assert [row["content"] for row in history] == [turn["question"], "테스트 모델 응답"]
                assert (
                    previous.requirements.room_mm == (3000, 4000)
                    and previous.basket.budget == 700_000
                )
                item = {"role": "bed", "sku": "fixture", "unit_price": 20000}
                order = {
                    "items": [item, {"role": "desk", "sku": "desk", "unit_price": 10000}],
                    "session_id": sid,
                    "quote_id": qid,
                    "room_mm": [3000, 4000],
                }

                def post(data):
                    return client.post(ROOT + "/purchases", headers=WRITE, json=data)

                def stock():
                    cur.execute(
                        "SELECT sku,stock FROM buildwise_interior.catalog_items WHERE company_id=%s",
                        (cid,),
                    )
                    return dict(cur.fetchall())

                assert post({**order, "items": [{**item, "unit_price": 1}]}).status_code == 409
                assert client.get(ROOT + "/purchases").json() == []
                assert post(order).status_code == 409
                assert (
                    client.post(ROOT + "/quotes/confirm", json=order, headers=WRITE).json() == qid
                )
                assert stock() == {"fixture": 2, "desk": 3}
                receipt = post(order)
                assert receipt.is_success, receipt.text
                assert receipt.json()["items"][0]["name"] == "테스트 침대"
                assert stock() == {"fixture": 1, "desk": 2}
                assert post(order).json() == receipt.json()
                assert stock() == {"fixture": 1, "desk": 2}
                next_order = {**order, "quote_id": str(uuid4())}
                assert client.post(
                    ROOT + "/quotes/confirm", json=next_order, headers=WRITE
                ).is_success
                cur.execute(
                    "UPDATE buildwise_interior.catalog_items SET stock=0 WHERE company_id=%s AND sku='fixture'",
                    (cid,),
                )
                assert post(order).json() == receipt.json()
                assert post(next_order).status_code == 409
                assert stock() == {"fixture": 0, "desk": 2}
                assert client.get(ROOT + "/purchases").json() == [receipt.json()]
                cur.execute(
                    "SELECT COUNT(*) FROM buildwise_interior.reference_quote_items WHERE company_id=%s AND quote_id=%s",
                    (cid, qid),
                )
                assert cur.fetchone() == (2,)
                customer = buyers[1]
                assert client.get(path).json()["messages"] == []
                assert client.get(ROOT + "/purchases").json() == []
                assert post(order).status_code == 404
                assert client.post(ROOT + "/messages", headers=WRITE, json=turn).status_code == 404
        finally:
            db.rollback()
            cur.execute(
                "SELECT COUNT(*) FROM buildwise_interior.companies WHERE company_id=%s", (cid,)
            )
            assert cur.fetchone() == (0,)
