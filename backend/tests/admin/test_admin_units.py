"""욕설 감지·정책 RAG·업무 보조 에이전트(로컬 규칙) 단위 검사."""

import re

import pytest

from app.admin import abuse, agents, company_policy_rag, store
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
