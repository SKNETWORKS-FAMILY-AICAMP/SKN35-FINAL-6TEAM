"""Five module checks. Only the CPU pair uses MySQL, through the SELECT guard."""

import os
import sqlite3
from contextlib import closing
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.admin import agents, company_policy_rag, store
from app.admin.work import forms
from app.db import customer_accounts
from app.db.catalog import list_compatibility
from app.domains.hardware.pc_consultation import designer, parts_db, service
from app.main import create_app
from tests.domains.hardware_workflow.test_pc_consult_api import SURVEY
from tests.module.db_flow import db as db


def _plan(survey):
    survey["_design"] = {"reasons": {}, "documents": []}
    return {"steps": ["cpu", "motherboard"], "reasons": {}, "allocations": {}, "criteria": []}


@pytest.fixture
def pair_response(db, monkeypatch, flow):
    with db.cursor(dictionary=True) as cur:
        cur.execute(
            "SELECT k.compatibility_id, k.part_a_id, k.part_b_id, k.support_status "
            "FROM part_compatibility k JOIN parts b ON b.part_id=k.part_a_id "
            "JOIN parts c ON c.part_id=k.part_b_id WHERE k.check_type='CPU_SUPPORT' "
            "AND k.bios_scope='ALL' AND k.support_status='SUPPORTED' "
            "AND b.category='motherboard' AND c.category='cpu' "
            "AND b.stock_quantity>0 AND c.stock_quantity>0 "
            "AND b.current_price>0 AND c.current_price>0 "
            "AND b.specs->>'$._provenance.source'=%s AND c.specs->>'$._provenance.source'=%s "
            "ORDER BY k.compatibility_id LIMIT 1",
            (parts_db.SHOP_SOURCE, parts_db.SHOP_SOURCE),
        )
        row = cur.fetchone()
    if not row:
        pytest.skip("Blocked: 판매 중인 공식 지원 조합 없음")
    ids = {"motherboard": row["part_a_id"], "cpu": row["part_b_id"]}
    evidence = next(
        r
        for r in list_compatibility(db, part_ids=ids.values())
        if r["compatibility_id"] == row["compatibility_id"]
    )
    assert evidence["source_url"].startswith("https://")

    class Snapshot:
        cursor = db.cursor

        def close(self):
            pass  # The fixture owns this connection.

    monkeypatch.setenv("BUILDWISE_RECORDER", "off")
    monkeypatch.setattr(parts_db, "get_connection", Snapshot)
    monkeypatch.setattr(designer, "enabled", lambda: False)
    monkeypatch.setattr(designer, "assess", lambda *a, **kw: [(True, "호환성만 검사", [])])
    monkeypatch.setattr(service, "plan", _plan)
    original = service.validate_selection
    observed = {}

    def trace(selected, *args, **kwargs):
        result = original(selected, *args, **kwargs)
        observed.update(ids=selected, checks=result)
        return result

    monkeypatch.setattr(service, "validate_selection", trace)
    survey = {**SURVEY, "mode": "new", "owned": {}, "problems": [], "budget": 5000000}
    with TestClient(create_app()) as client:
        prefix = "/api/pc-consult/sessions"
        session = client.post(prefix, headers={"X-Buildwise-Customer-Session": "guest"})
        assert session.status_code == 201
        path = prefix + "/" + session.json()["session_id"]
        planned = client.post(path + "/plan", json={"survey": survey})
        assert planned.status_code == 200, planned.text
        answer = client.post(path + "/validations", json={"survey": survey, "selected": ids})
        assert answer.status_code == 200, answer.text
    check = next(c for c in answer.json()["checks"] if c["code"] == "CPU_SUPPORT")
    raw = next(c for c in observed["checks"] if c["check_type"] == "CPU_SUPPORT")
    flow.begin(
        "DB 지원표",
        "PC 검증 API",
        inputs=ids,
        mode="SELECT + TestClient",
        exclusions="설계·성능 평가 고정, 전체 조립 판정 제외",
    )
    flow.equal("검증 부품", ids, observed["ids"])
    flow.equal("지원표 번호", [row["compatibility_id"]], raw["compatibility_ids"])
    return row, evidence, check


@pytest.mark.skipif(os.getenv("RUN_MYSQL_TESTS") != "1", reason="--with-db")
def test_pair_source(pair_response, flow):
    _, evidence, check = pair_response
    flow.equal("제조사 출처", evidence["source_url"], check["sources"][0]["url"])


@pytest.mark.skipif(os.getenv("RUN_MYSQL_TESTS") != "1", reason="--with-db")
def test_pair_support(pair_response, flow):
    row, _, check = pair_response
    flow.equal("CPU 지원", {"SUPPORTED": "PASS"}[row["support_status"]], check["status"])


def test_policy_payload(monkeypatch, flow):
    """Prime the other shop first. Document IDs and revisions are local to each DB."""
    monkeypatch.setattr(company_policy_rag, "_company_cache", {})
    monkeypatch.setattr(company_policy_rag, "_embedder", lambda: None)
    monkeypatch.setattr(company_policy_rag, "public_points", lambda: ())
    monkeypatch.setattr(agents.llm, "provider", lambda: "openai")
    capture = Mock(return_value=(None, "local"))
    monkeypatch.setattr(agents.llm, "structured", capture)
    flow.begin(
        "회사별 정책 검색",
        "AI 요청 본문",
        inputs={"doc_id": 1, "version": 1},
        mode="회사별 SQLite + 키워드 검색",
        exclusions="외부 전송·로그인 제외",
    )
    for step, (company, stamp) in enumerate(
        (("A", "10:00:00"), ("B", "10:00:01"), ("A", "10:00:01")), 1
    ):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute(
                "CREATE TABLE admin_documents(doc_id,title,kind,content,version,updated_at,status)"
            )
            conn.execute(
                "INSERT INTO admin_documents VALUES (1,'배송비 정책','shipping',?,1,?,'INDEXED')",
                (f"{company}사 전용 배송비 정책", "2026-12-24 " + stamp),
            )
            agents.triage_agent(conn, {"summary": "배송비", "customer_request": "배송비 정책"})
        assert capture.call_count == step
        texts = [e["text"] for e in capture.call_args.args[2]["evidence"]]
        flow.equal(
            f"{step}차 {company}사 요청 문단 ({stamp})", [f"{company}사 전용 배송비 정책"], texts
        )


def test_company_history(monkeypatch, flow):
    flow.begin(
        "동일 상담 ID",
        "회사별 메시지",
        inputs={"session": "same"},
        mode="SQLite",
        exclusions="공유 DB 저장 제외",
    )
    with closing(sqlite3.connect(":memory:")) as conn:

        class Cursor:
            def execute(self, sql, params):
                self.rows = conn.execute(sql.replace("%s", "?"), params)

            def fetchone(self):
                return self.rows.fetchone()

            def fetchall(self):
                return [(role, text, datetime.fromisoformat(ts)) for role, text, ts in self.rows]

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

        conn.execute("ATTACH DATABASE ':memory:' AS dev_database")
        conn.execute("ATTACH DATABASE ':memory:' AS buildwise_interior")
        for schema in ("dev_database", "buildwise_interior"):
            conn.execute(
                f"CREATE TABLE {schema}.consultation_sessions(company_id,customer_id,session_id)"
            )
            conn.execute(
                f"CREATE TABLE {schema}.consultation_messages(company_id,session_id,role,content,created_at,message_id)"
            )
            for company in (1, 2):
                conn.execute(
                    f"INSERT INTO {schema}.consultation_sessions VALUES (?,7,'same')", (company,)
                )
                conn.execute(
                    f"INSERT INTO {schema}.consultation_messages VALUES (?,'same','user',?,'2026-12-24',1)",
                    (company, f"{schema}-{company}"),
                )
        for fn in ("get_connection", "get_pooled_connection"):
            monkeypatch.setattr(
                customer_accounts, fn, lambda: SimpleNamespace(cursor=Cursor, close=lambda: None)
            )
        for domain, schema in (("hardware", "dev_database"), ("interior", "buildwise_interior")):
            for company in (1, 2):
                shop = customer_accounts.Storefront(company_id=company, domain=domain)
                rows = customer_accounts.consultation_messages(shop, 7, "same")
                flow.equal(f"{domain}-{company}", [f"{schema}-{company}"], [r[1] for r in rows])


def test_wrong_stock(flow):
    flow.begin(
        "재고 조회",
        "서버 폼 검증",
        inputs={"part_id": 11},
        mode="SQLite",
        exclusions="실제 재고 변경 제외",
    )
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE admin_tool_runs(tool_run_id,run_id,tool,ok,result)")
        request = {"part_ids": [11]}
        for key, part in enumerate((11, 22), 1):
            snapshot = {"items": [dict(part_id=part, on_hand=1, safety_stock=2, registered=True)]}
            conn.execute(
                "INSERT INTO admin_tool_runs VALUES (?,1,'read_stock',1,?)",
                (key, store.dumps(snapshot)),
            )
            if key == 1:
                ref = SimpleNamespace(ok=True, result=snapshot, tool_run_id=key)
                form = forms.build("STOCK_CHECK", request, {"read_stock": ref})
            form["sources"]["read_stock"] = key
            form["fields"]["items"]["tool_run_id"] = key
            errors = forms.check(conn, 1, "STOCK_CHECK", request, form)
            if key == 1:
                flow.equal("동일 상품 허용", [], errors)
            else:
                flow.equal(
                    "다른 상품 거부", True, any("조회 결과에 없는 부품" in e for e in errors)
                )
