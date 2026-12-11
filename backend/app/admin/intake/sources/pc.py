"""하드웨어 기록은 팀 읽기 함수를 재사용한다."""

from datetime import datetime

from app.db.connection import get_connection
from app.recorder import reads


def sessions(company_id):
    with get_connection() as source:
        cursor = source.cursor()
        cursor.execute(
            "SELECT session_id,COALESCE(MAX(seq),0) FROM agent_events WHERE company_id=%s GROUP BY session_id",
            (company_id,),
        )
        last = {session_id: int(seq) for session_id, seq in cursor.fetchall()}
    before = None
    while True:
        page = reads.list_consultations(company_id, include_test=True, before=before, limit=100)
        for item in page["items"]:
            yield {**item, "recorded_events": last.get(item["session_id"], 0)}
        value = page["next_before"]
        if value is None:
            break
        at, session_id = value.split("|", 1)
        before = (datetime.fromisoformat(at).replace(tzinfo=None), session_id)


def events(company_id, session_id, after):
    return reads.events_after(company_id, session_id, after) or []


def issues(company_id):
    with get_connection() as source:
        cursor = source.cursor(dictionary=True)
        cursor.execute(
            "SELECT issue_id,session_id,kind,status,reason,created_at FROM issues WHERE company_id=%s",
            (company_id,),
        )
        return cursor.fetchall()
