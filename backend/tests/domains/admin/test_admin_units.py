"""욕설 감지·정책 RAG·업무 보조 에이전트(로컬 규칙) 단위 검사."""

import re

import pytest

from app.admin import abuse, agents, company_policy_rag, service, store
from app.admin.team_tables import TEAM_COLUMNS
from app.core.config import REPO_ROOT


def test_profanity_variants_are_caught_and_masked():
    for text in ("시1발 진짜", "씨 발 뭐하냐", "ㅅㅂ 장난하냐", "개새끼야", "존나 느리네"):
        found = abuse.detect(text, model={"prior": 0, "weights": {}, "threshold": 99})
        assert found.flagged and found.confidence == "HIGH", text
        assert "*" in found.masked, text


def test_harmless_words_are_not_profanity():
    for text in (
        "전염병 예방 수칙",
        "시바견 사진 보여줘",
        "새끼손가락이 아파요",
        "그래픽카드 교환 문의드립니다",
    ):
        assert not abuse.lexicon_hits(text), text


def test_naive_bayes_train_and_score():
    model = abuse.train(
        ["좋은 제품이네요", "배송 빠르네요", "꺼져 쓰레기야", "닥쳐 쓰레기"],
        [0, 0, 1, 1],
        min_count=1,
    )
    assert abuse.nb_score(model, "쓰레기 같은") > abuse.nb_score(model, "제품 좋네요")


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(company_policy_rag, "_embedder", lambda: None)
    company_policy_rag.public_points.cache_clear()
    connection = store.connect(tmp_path / "unit.sqlite3")
    store.init_schema(connection)
    yield connection
    connection.close()


def test_public_policy_rag_finds_withdrawal_article(db):
    hits = company_policy_rag.retrieve(db, "청약철회 7일 이내 반품", limit=3)
    assert any("청약철회" in h.text for h in hits)
    assert all(h.scope == "public" for h in hits)


def test_local_triage_routes_by_type(db, monkeypatch):
    monkeypatch.setenv("BUILDWISE_ADMIN_AGENT_PROVIDER", "local")
    cases = {
        "받은 지 이틀 된 메모리가 불량이라 교환해 주세요": ("ISSUE", "CONSULT"),
        "전원 누르면 팬만 돌고 화면이 안 켜져요": ("ERROR", "CONSULT"),
        "보상 안 해주면 소비자원에 신고하겠습니다": ("CLAIM", "CONSULT"),
        "사무실 PC 10대 대량 구매 견적 부탁드려요": ("SALES", "SALES"),
    }
    for request, (type_, team) in cases.items():
        handoff = {
            "summary": request,
            "customer_request": request,
            "check_points": [],
            "sentiment": "CALM",
            "needs_human": False,
        }
        result, cited, by = agents.triage_agent(db, handoff)
        assert (result["type"], result["department"]) == (type_, team), request
        assert by == "local-rules"
        assert all(c["chunk_key"] in result["evidence_keys"] for c in cited)


def test_triage_drops_made_up_citations(db, monkeypatch):
    monkeypatch.setenv("BUILDWISE_ADMIN_AGENT_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")

    def fake(*_args, **_kwargs):
        return (
            {
                "type": "ISSUE",
                "department": "AS",
                "priority": "HIGH",
                "title": "교환",
                "suggestion": "교환 접수 [fake:없는근거] 진행",
                "evidence_keys": ["fake:없는근거"],
            },
            "openai:test",
        )

    monkeypatch.setattr(agents.llm, "structured", fake)
    handoff = {
        "summary": "불량 교환",
        "customer_request": "불량 교환 요청",
        "check_points": [],
        "sentiment": "CALM",
        "needs_human": False,
    }
    result, cited, by = agents.triage_agent(db, handoff)
    assert result["evidence_keys"] == [] and cited == []
    assert "fake:" not in result["suggestion"] and by == "openai:test"


def test_local_only_overrides_openai(monkeypatch):
    from app.admin import llm

    monkeypatch.setenv("BUILDWISE_ADMIN_AGENT_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    assert llm.provider() == "openai"
    with llm.local_only():
        assert llm.provider() == "local"
    assert llm.provider() == "openai"


def test_team_mirror_matches_team_erd(db):
    """현재 팀 표는 ERD와 비교하고, 폐기된 세 표는 화면 호환용 로컬 투영으로 검증한다."""
    erd = (REPO_ROOT / "docs" / "database" / "erd" / "schema.mmd").read_text(encoding="utf-8")
    for table, columns in TEAM_COLUMNS.items():
        block = re.search(rf"^\s*{table}\s*\{{(.*?)\}}", erd, re.S | re.M)
        legacy_sources = {
            "users": "accounts",
            "consultations": "consultation_sessions",
            "messages": "consultation_messages",
        }
        if table in legacy_sources:
            # 옛 원격 표를 다시 요구하지 않는다. 새 원본은 있어야 한다.
            definitions = (
                erd
                + "\n"
                + "\n".join(
                    source.read_text(encoding="utf-8")
                    for source in (REPO_ROOT / "backend/app/db/sql/migrations").glob("*.sql")
                )
            )
            assert re.search(rf"\b{legacy_sources[table]}\s*[{{(]", definitions), table
        else:
            assert block, table
            erd_columns = tuple(
                line.split()[1]
                for line in block.group(1).strip().splitlines()
                if len(line.split()) >= 2
            )
            assert erd_columns == columns, table
        mirror = tuple(r[1] for r in db.execute(f"PRAGMA table_info({table})"))
        assert mirror == columns, table


def test_admin_tables_all_have_prefix(db):
    names = {
        r[0]
        for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    assert names - set(TEAM_COLUMNS) and all(
        n.startswith("admin_") for n in names - set(TEAM_COLUMNS)
    )


def test_older_mirror_db_gets_columns_added_later(tmp_path):
    """먼저 만들어진 사본 DB 를 열면 나중에 생긴 칸이 더해지고, 자료는 그대로다.

    CREATE TABLE IF NOT EXISTS 는 이미 있는 표를 고치지 않아, 2026-12-27 에 team_status 를
    더했을 때 옛 DB 가 "has 5 columns but 6 values were supplied" 로 막혔다.
    """
    import sqlite3

    path = tmp_path / "old_shape.sqlite3"
    old = sqlite3.connect(path)
    old.executescript(
        """
        CREATE TABLE consultations (
          consultation_id INTEGER PRIMARY KEY,
          user_id         INTEGER NOT NULL,
          purpose         VARCHAR(100) NOT NULL,
          requirements    TEXT NOT NULL,
          created_at      VARCHAR(30) NOT NULL
        );
        INSERT INTO consultations VALUES (1, 7, 'PC 상담', '{}', '2026-12-01T00:00:00Z');
        """
    )
    old.commit()
    assert "team_status" not in {r[1] for r in old.execute("PRAGMA table_info(consultations)")}
    old.close()

    fresh = sqlite3.connect(path)
    store.init_schema(fresh)
    fresh.commit()
    assert "team_status" in {r[1] for r in fresh.execute("PRAGMA table_info(consultations)")}
    assert fresh.execute(
        "SELECT consultation_id, purpose, team_status FROM consultations"
    ).fetchall() == [(1, "PC 상담", "active")]
    fresh.close()


def test_consultation_list_carries_issue_and_abuse_tags(db):
    """목록 줄에 붙일 이슈 갈래·단계·급함과 욕설 표시가 함께 나온다 (2026-12-28)."""
    now = store.now()
    db.execute(
        """INSERT INTO users (user_id, display_name, created_at)
           VALUES (7001, '시험고객', ?)""",
        (now,),
    )
    db.execute(
        """INSERT INTO consultations
             (consultation_id, user_id, purpose, requirements, created_at)
           VALUES (7101, 7001, 'PC 상담', '{}', ?)""",
        (now,),
    )
    db.execute(
        """INSERT INTO admin_tickets
             (ticket_id, consultation_id, user_id, type, status, priority, title,
              evidence, created_at)
           VALUES (7201, 7101, 7001, 'CLAIM', 'CLASSIFIED', 'URGENT', '교환 요청', '[]', ?)""",
        (now,),
    )
    db.execute(
        """INSERT INTO admin_abuse_flags
             (user_id, consultation_id, kind, matched_text, status, created_at)
           VALUES (7001, 7101, 'PROFANITY', '***', 'OPEN', ?)""",
        (now,),
    )
    db.commit()

    found = next(
        row for row in service.consultations(db, limit=200) if row["consultation_id"] == 7101
    )
    assert found["issue_type"] == "CLAIM"
    assert found["issue_step"] == "CLASSIFIED"
    assert found["issue_level"] == "URGENT"
    assert found["abusive"]

    # 이슈가 없는 상담은 꼬리표가 모두 비어 있다
    db.execute(
        """INSERT INTO consultations
             (consultation_id, user_id, purpose, requirements, created_at)
           VALUES (7102, 7001, 'PC 상담', '{}', ?)""",
        (now,),
    )
    db.commit()
    plain = next(
        row for row in service.consultations(db, limit=200) if row["consultation_id"] == 7102
    )
    assert plain["issue_type"] is None
    assert not plain["abusive"]


def test_scan_abuse_finds_stretched_profanity(db):
    """상담을 열면 고객 말을 검사한다. '시이발' 처럼 늘려 쓴 말도 잡는다 (2026-12-28)."""
    now = store.now()
    db.execute(
        "INSERT INTO users (user_id, display_name, created_at) VALUES (7301, '시험고객', ?)",
        (now,),
    )
    db.execute(
        """INSERT INTO consultations
             (consultation_id, user_id, purpose, requirements, created_at)
           VALUES (7401, 7301, 'PC 상담', '{}', ?)""",
        (now,),
    )
    for message_id, said in ((1, "시이발"), (2, "게이밍 PC 보려고요"), (3, "견적 부탁드려요")):
        db.execute(
            """INSERT INTO messages
                 (message_id, consultation_id, role, content, created_at)
               VALUES (?, 7401, 'user', ?, ?)""",
            (message_id, said, now),
        )
    db.commit()

    assert service.scan_abuse(db, 7401) >= 1
    # 두 번 열어도 같은 말을 또 세지 않는다
    assert service.scan_abuse(db, 7401) == 0

    kinds = {
        row["message_id"]: row["kind"]
        for row in store.rows(
            db.execute(
                "SELECT message_id, kind FROM admin_abuse_flags WHERE consultation_id = 7401"
            )
        )
    }
    assert kinds.get(1) == "PROFANITY", "늘려 쓴 욕설은 사전으로 확실히 잡혀야 한다"
    assert kinds.get(3) is None, "평범한 말은 걸리지 않아야 한다"
    # 원문은 남기지 않고 가린 글만 둔다
    saved = store.row(db.execute("SELECT matched_text FROM admin_abuse_flags WHERE message_id = 1"))
    assert "시이발" not in saved["matched_text"]


def _three_customers(db):
    """등급 시험용 고객 셋을 넣는다: 우수(2건) · 구매(1건) · 상담만(0건)."""
    now = store.now()
    for user_id, name in ((9001, "우수손님"), (9002, "구매손님"), (9003, "상담손님")):
        db.execute(
            "INSERT INTO users (user_id, display_name, created_at) VALUES (?, ?, ?)",
            (user_id, name, now),
        )
    paid = [(9001, 500), (9001, 700), (9002, 300)]
    for i, (user_id, amount) in enumerate(paid, start=1):
        db.execute(
            """INSERT INTO quotes (quote_id, user_id, consultation_type, total_amount,
                   paid_at, payment_reference, performance_goal_snapshot, created_at)
                VALUES (?, ?, 'NEW_BUILD', ?, ?, ?, '{}', ?)""",
            (8000 + i, user_id, amount, now, f"PAY{i}", now),
        )
    db.execute(
        """INSERT INTO consultations (consultation_id, user_id, purpose, requirements, created_at)
            VALUES (7001, 9003, 'PC 상담', '{}', ?)""",
        (now,),
    )
    db.commit()
    return {"display_name": "검사원", "user_id": 1}


def test_customer_grade_and_counts(db):
    """등급은 구매 기록으로 매긴다 (2026-12-28 사용자 결정)."""

    staff = _three_customers(db)
    rows = service.customers(db, staff)
    assert len(rows) == 3
    for row in rows:
        assert row["grade"] in service.GRADES
        if row["status"] != "BLOCKED":
            want = "vip" if row["quotes"] >= 2 else ("buyer" if row["quotes"] else "talker")
            assert row["grade"] == want
    sums = service.customer_counts(db, staff)
    assert sums["all"] == len(rows)
    assert sums["vip"] == len([r for r in rows if r["grade"] == "vip"])


def test_customer_filters_and_sort(db):
    """조회 조건과 차례가 먹는다 (2026-12-28)."""
    staff = _three_customers(db)
    assert all(r["quotes"] == 0 for r in service.customers(db, staff, bought="no"))
    assert all(r["grade"] == "talker" for r in service.customers(db, staff, grade="talker"))
    by_spent = [r["spent"] for r in service.customers(db, staff, sort="spent")]
    assert by_spent == sorted(by_spent, reverse=True)
    # 앞으로 가입한 고객은 없으므로 빈 목록이어야 한다
    assert service.customers(db, staff, since="2999-01-01") == []


def test_customer_note_stacks_up(db):
    """고객 쪽지는 덮어쓰지 않고 쌓인다 (2026-12-28 사용자 요청)."""
    staff = _three_customers(db)
    who = service.customers(db, staff)[0]["user_id"]
    service.add_customer_note(db, staff, who, "첫 쪽지")
    notes = service.add_customer_note(db, staff, who, "둘째 쪽지")
    assert [n["body"] for n in notes] == ["둘째 쪽지", "첫 쪽지"]
    assert notes[0]["written_by"] == "검사원"
    with pytest.raises(service.Invalid):
        service.add_customer_note(db, staff, who, "   ")
    assert service.customer_detail(db, staff, who)["notes"][0]["body"] == "둘째 쪽지"


def test_customer_insight_groups(db):
    """에이전트 명단은 다섯 갈래를 낸다 (2026-12-28 사용자 요청)."""
    staff = _three_customers(db)
    out = service.customer_insight(db, staff)
    keys = [g["key"] for g in out["groups"]]
    assert keys == ["vip", "big", "warm", "quiet", "watch"]
    for group in out["groups"]:
        assert group["total"] >= len(group["rows"])
        assert len(group["rows"]) <= 10
        for row in group["rows"]:
            assert row["grade"] in service.GRADES


def test_customer_sort_both_ways(db):
    """차례는 무엇으로 + 오름/내림으로 나뉜다 (2026-12-28 사용자 지적)."""
    staff = _three_customers(db)
    down = [r["spent"] for r in service.customers(db, staff, sort="spent")]
    assert down == sorted(down, reverse=True)
    # 값이 없는 줄(구매 0 원)은 어느 방향이든 맨 뒤로 간다
    up = service.customers(db, staff, sort="spent", asc=True)
    assert [r["spent"] for r in up if r["spent"]] == sorted([r["spent"] for r in up if r["spent"]])
    assert up[-1]["spent"] == 0
    # 마지막으로 산 날이 목록에 실린다
    assert any(r["last_buy"] for r in service.customers(db, staff))


def test_fresh_and_watch_filters(db):
    """신규 가입과 제한 검토로 거른다 (2026-12-28 사용자 요청)."""
    staff = _three_customers(db)
    # 시험 고객은 방금 넣었으므로 모두 신규다
    assert len(service.customers(db, staff, only="fresh")) == 3
    assert service.customer_counts(db, staff)["fresh"] == 3
    assert service.customers(db, staff, only="watch") == []


def test_send_customers_and_finish(db):
    """고객을 판매·센터장에 넘기고 처리 표시를 한다 (2026-12-28 사용자 요청)."""
    staff = _three_customers(db)
    ids = [r["user_id"] for r in service.customers(db, staff)][:2]
    rows = service.send_customers(db, staff, "SALES", "우수 고객 보기", "", ids)
    assert len(rows) == 1
    assert rows[0]["target_name"] == "판매 관리"
    assert rows[0]["how_many"] == 2
    assert rows[0]["user_ids"] == ids
    assert rows[0]["done_at"] is None
    done = service.finish_handoff(db, staff, rows[0]["handoff_id"], "연락함")
    assert done[0]["done_at"] and done[0]["done_by"] == "검사원"
    with pytest.raises(service.Invalid):
        service.finish_handoff(db, staff, rows[0]["handoff_id"])
    with pytest.raises(service.Invalid):
        service.send_customers(db, staff, "SALES", "빈 명단", "", [])
    with pytest.raises(service.Invalid):
        service.send_customers(db, staff, "NOWHERE", "잘못된 자리", "", ids)
    # 센터장 쪽만 따로 볼 수 있다
    service.send_customers(db, staff, "CENTER", "제한 검토 보고", "", ids)
    assert len(service.customer_handoffs(db, staff, target="CENTER")) == 1
    assert len(service.customer_handoffs(db, staff, open_only=True)) == 1


def test_block_span_expires(db):
    """이용 제한에 기간을 두면 그 시각이 지나 저절로 풀린다 (2026-12-28 사용자 요청)."""
    staff = _three_customers(db)
    # 제한한 사람을 admin_staff 에 남기므로 직원 줄이 있어야 한다
    db.execute(
        """INSERT INTO admin_staff (staff_id, login_id, password_hash, display_name, role, created_at)
           VALUES (1, 'checker', 'x', '검사원', 'ADMIN', ?)""",
        (store.now(),),
    )
    who = service.customers(db, staff)[0]["user_id"]
    # 10분 제한: 지금은 제한 중
    service.block_customer(db, staff, who, "시험용 사유", amount=10, unit="minute")
    row = store.row(
        db.execute("SELECT blocked_until FROM admin_user_blocks WHERE user_id = ?", (who,))
    )
    assert row["blocked_until"] and row["blocked_until"] > store.now()
    assert service.customer_detail(db, staff, who)["customer"]["status"] == "BLOCKED"
    assert service.customer_counts(db, staff)["blocked"] == 1

    # 끝 시각을 지난 것으로 바꾸면 제한이 풀린 것으로 본다
    db.execute(
        "UPDATE admin_user_blocks SET blocked_until = ? WHERE user_id = ?",
        ("2020-01-01T00:00:00Z", who),
    )
    assert service.customer_detail(db, staff, who)["customer"]["status"] == "ACTIVE"
    assert service.customer_counts(db, staff)["blocked"] == 0

    # '풀 때까지' 는 끝 시각이 없다
    other = service.customers(db, staff)[1]["user_id"]
    service.block_customer(db, staff, other, "끝 없는 제한")
    kept = store.row(
        db.execute("SELECT blocked_until FROM admin_user_blocks WHERE user_id = ?", (other,))
    )
    assert kept["blocked_until"] is None

    # 지난 시각을 직접 주면 막는다
    third = service.customers(db, staff)[2]["user_id"]
    with pytest.raises(service.Invalid):
        service.block_customer(db, staff, third, "사유", until="2020-01-01T00:00:00Z")
    # 10 년을 넘기는 기간은 막는다
    with pytest.raises(service.Invalid):
        service.block_customer(db, staff, third, "사유", amount=50, unit="day")
        service.block_customer(db, staff, third, "사유", amount=99999, unit="day")


def test_big_spender_filter(db):
    """고객 조회에서 '고액 구매' 를 고르면 구매액 차례로 나온다 (2026-12-28)."""
    staff = _three_customers(db)
    rows = service.customers(db, staff, only="big")
    assert rows and all(r["quotes"] >= 1 for r in rows)
    assert [r["spent"] for r in rows] == sorted([r["spent"] for r in rows], reverse=True)
