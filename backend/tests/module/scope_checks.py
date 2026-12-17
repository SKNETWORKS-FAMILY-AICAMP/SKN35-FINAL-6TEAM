"""Explicit read-only database and local provider checks."""

import os
from unittest.mock import Mock

import pytest
from db_flow import db as db

from app.domains.hardware.pc_consultation import advisor


@pytest.mark.skipif(os.getenv("RUN_MYSQL_TESTS") != "1", reason="DB 조회 설정 필요")
@pytest.mark.parametrize("table", ["consultation_sessions", "consultation_messages", "accounts"])
def test_table_contract(db, table, flow):
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT COLUMN_NAME,COLUMN_KEY FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION",
            (table,),
        )
        fields = cursor.fetchall()
        assert fields
        cursor.execute(f"SELECT * FROM `{table}` LIMIT 0")
        names = [d[0] for d in cursor.description]
        cursor.fetchall()
        flow.begin(
            "현재 DB",
            table,
            inputs={"table": table},
            mode="SELECT",
            exclusions="원문·계정 정보 저장 제외",
        )
        flow.equal("컬럼 수", len(fields), len(names))
        assert names == [f[0] for f in fields]
        pk = ",".join("`" + field.replace("`", "``") + "`" for field, key in fields if key == "PRI")
        assert pk
        cursor.execute(f"SELECT COUNT(*),COUNT(DISTINCT {pk}) FROM `{table}`")
        total, distinct = cursor.fetchone()
        flow.equal("전체 행과 고유 PK 수", total, distinct)
        assert total > 0


def test_disabled_provider_blocks_ungrounded_text(monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "local")
    retrieve = Mock(side_effect=AssertionError("unexpected retrieval"))
    monkeypatch.setattr(advisor, "_retrieve", retrieve)
    with pytest.raises(advisor.AdvisorError, match="상담 모델이 연결되어 있지 않습니다"):
        advisor.advise("어떤 규격인가요?", {}, [])
    retrieve.assert_not_called()
