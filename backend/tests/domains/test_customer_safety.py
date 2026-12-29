"""Customer chat guardrails: a notice for clear profanity and the admin block lookup."""

import logging
import sqlite3
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.consultation import safety

CLEAR = [
    "씨발 왜 이래",
    "시발아 견적 다시 내",
    "ㅅㅂ 답답하네",
    "ㅂㅅ같은 상담이네",
    "병신 같은 추천이야",
    "개새끼들아",
    "좆같네 진짜",
    "지랄하지 말고 알려줘",
    "시1발 뭐야",
    "아시발 뭐야",
    "진짜시발",
    "이런시발놈아",
    "개시발 뭐야",
    "시팔 진짜",
    "씨1발",
    "너 미친놈이냐",
    "what the fuck",
    "this is shit",
]
# PC 와 가구 상담에서 흔한 말. 하나라도 걸리면 평범한 손님에게 경고가 뜬다.
EVERYDAY = [
    "컴퓨터가 자꾸 꺼져요",
    "게임하다가 전원이 꺼져서 문의합니다",
    "마감이 닥쳐서 빨리 사야 해요",
    "책상 두 개 새로 사고 싶어요",
    "서랍 한 개 색깔은 흰색이면 좋겠어요",
    "새끼손가락 크기 책상",
    "강아지 새끼가 있어서 낮은 침대가 좋아요",
    "시바견이랑 같이 지내요",
    "전염병 때문에 재택근무해요",
    "나사 대가리가 뭉개졌어요",
    "졸라 비싸네요 좀 싼 걸로",
    "시발점 근처 가게예요",
    "출시발표 언제 해요",
    "부품은 동시발송 되나요",
    "정시발송 부탁드려요",
    "오후 5시발송 가능한가요",
    "작동시발생하는 소음이 커요",
    "게임 실행시발열이 심해요",
    "여덟시팔분에 도착해요",
    "신제품출시발표일정이궁금해요",
    "등신대 거울 있나요",
    "병 주둥이가 넓은 화병",
    "가로는 3m, 세로는 4.5m예요",
    "예산은 150만원이고 게임용이에요",
]


@pytest.mark.parametrize("text", CLEAR)
def test_clear_profanity_is_caught(text):
    assert safety.has_profanity(text)


@pytest.mark.parametrize("text", EVERYDAY)
def test_everyday_talk_is_never_flagged(text):
    assert not safety.has_profanity(text)


def test_words_are_not_joined_across_spaces():
    # 공백을 지워 이어 붙이면 "개 새끼"·"시 발" 같은 우연한 조합이 생긴다.
    assert not safety.has_profanity("의자 한 개 새끼고양이용 방석 한 개")
    assert not safety.has_profanity("오전 시 발송 가능한가요")


def store_at(path, calls=None):
    calls = calls if calls is not None else []
    return SimpleNamespace(
        current_mode=lambda: "demo",
        current_storefront=lambda: "pc",
        set_mode=lambda value: calls.append(("mode", value)),
        set_storefront=lambda value: calls.append(("storefront", value)),
        database_path=lambda: path,
    )


@pytest.fixture
def team_file(tmp_path):
    path = tmp_path / "admin_team.sqlite3"
    database = sqlite3.connect(path)
    database.execute(
        # blocked_until 은 실제 스키마(app/admin/sql/admin_schema.sql)에 있는 열이다.
        # 여기 빠져 있어서 기간 만료를 보는 질의가 돌지 않았다 (이슈 #244).
        "CREATE TABLE admin_user_blocks (block_id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,"
        " reason TEXT NOT NULL, blocked_at TEXT NOT NULL, blocked_until TEXT, unblocked_at TEXT)"
    )
    database.executemany(
        "INSERT INTO admin_user_blocks (user_id, reason, blocked_at, blocked_until, unblocked_at)"
        " VALUES (?, 'fixture', '2026-12-28T00:00:00Z', ?, ?)",
        [
            (7, None, None),
            (8, None, "2026-12-28T01:00:00Z"),
            (9, None, "2026-12-28T01:00:00Z"),
            (9, None, None),
            # 기간이 이미 지난 차단. 풀린 것으로 보아야 한다 (이슈 #244).
            (10, "2026-12-28T02:00:00Z", None),
        ],
    )
    database.commit()
    database.close()
    return path


def test_sqlite_lookup_counts_only_blocks_that_are_not_lifted(team_file):
    calls = []
    store = store_at(team_file, calls)
    assert safety._blocked_in_sqlite("interior", 7, store) is True
    assert safety._blocked_in_sqlite("interior", 8, store) is False
    assert safety._blocked_in_sqlite("interior", 9, store) is True
    assert safety._blocked_in_sqlite("interior", 10, store) is False
    # 어드민 데이터 모드는 읽는 동안만 바꾸고 원래대로 돌려 둔다.
    assert calls[:4] == [
        ("mode", "team"),
        ("storefront", "interior"),
        ("mode", "demo"),
        ("storefront", "pc"),
    ]


def test_sqlite_lookup_does_not_create_a_missing_file(tmp_path):
    missing = tmp_path / "never-made.sqlite3"
    assert safety._blocked_in_sqlite("pc", 7, store_at(missing)) is False
    assert not missing.exists()


def test_sqlite_lookup_cannot_write(team_file):
    # 읽기 전용으로만 열므로 이 함수가 어드민 파일을 바꾸는 일은 없다.
    before = team_file.read_bytes()
    safety._blocked_in_sqlite("pc", 7, store_at(team_file))
    assert team_file.read_bytes() == before


@pytest.mark.parametrize(
    ("storefront", "schema"), [("pc", "dev_database"), ("interior", "buildwise_interior")]
)
def test_mysql_lookup_reads_the_storefront_schema_only(monkeypatch, storefront, schema):
    from app.db import connection as database

    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(1,), None]
    monkeypatch.setattr(database, "get_pooled_connection", lambda: connection)

    assert safety._blocked_in_mysql(storefront, 21) is True
    assert safety._blocked_in_mysql(storefront, 22) is False
    sql, params = cursor.execute.call_args.args
    assert sql.startswith(f"SELECT 1 FROM {schema}.admin_user_blocks WHERE user_id=%s")
    assert "unblocked_at IS NULL" in sql and params[0] == 22
    # 기간을 정한 차단은 그 때가 지나면 풀려야 한다 (이슈 #244). 지금 시각을 함께 넘긴다.
    assert "blocked_until" in sql and len(params) == 2
    assert connection.close.call_count == 2


def test_the_lookup_follows_the_admin_storage_backend(monkeypatch):
    from app.admin import store

    seen = []
    monkeypatch.setattr(
        safety, "_blocked_in_mysql", lambda front, user: seen.append(("mysql", front, user)) or True
    )
    monkeypatch.setattr(
        safety,
        "_blocked_in_sqlite",
        lambda front, user, _store: seen.append(("sqlite", front, user)) or False,
    )
    monkeypatch.setattr(store, "admin_db_backend", lambda: "mysql")
    assert safety._read_block("pc", 4) is True
    monkeypatch.setattr(store, "admin_db_backend", lambda: "sqlite")
    assert safety._read_block("interior", 5) is False
    assert seen == [("mysql", "pc", 4), ("sqlite", "interior", 5)]


def test_guests_and_unknown_storefronts_are_never_looked_up(monkeypatch):
    def read(*_):
        raise AssertionError("차단 목록을 읽으면 안 되는 경우입니다.")

    monkeypatch.setattr(safety, "_read_block", read)
    assert safety.is_blocked("pc", None) is False
    assert safety.is_blocked("garden", 7) is False
    safety.require_active("pc", None)


def test_a_blocked_customer_is_refused_with_403(monkeypatch):
    monkeypatch.setattr(safety, "_read_block", lambda front, user: (front, user) == ("interior", 5))
    safety.require_active("pc", 5)
    safety.require_active("interior", 6)
    with pytest.raises(HTTPException) as refused:
        safety.require_active("interior", 5)
    assert refused.value.status_code == 403
    assert refused.value.detail == safety.BLOCKED_DETAIL


def test_a_failed_lookup_lets_the_customer_through_and_is_logged_once(monkeypatch, caplog):
    monkeypatch.setattr(safety, "_warned", set())

    def read(*_):
        raise OSError("secret-host refused the connection")

    monkeypatch.setattr(safety, "_read_block", read)
    with caplog.at_level(logging.WARNING, logger=safety.log.name):
        assert safety.is_blocked("pc", 3) is False
        assert safety.is_blocked("pc", 4) is False
        safety.require_active("pc", 3)
    warnings = [row for row in caplog.records if row.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "secret-host" not in caplog.text
