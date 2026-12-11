"""가구 기록은 buildwise_interior의 해당 회사만 읽는다."""

from app.db.connection import get_connection


def sessions(company_id):
    with get_connection() as source:
        cursor = source.cursor(dictionary=True)
        cursor.execute(
            "SELECT session_id,created_at,status,last_event_seq AS recorded_events FROM buildwise_interior.consultation_sessions WHERE company_id=%s ORDER BY created_at,session_id",
            (company_id,),
        )
        return cursor.fetchall()


def events(company_id, session_id, after):
    with get_connection() as source:
        cursor = source.cursor(dictionary=True)
        cursor.execute(
            "SELECT seq,type,status,occurred_at,message FROM buildwise_interior.agent_events WHERE company_id=%s AND session_id=%s AND seq>%s ORDER BY seq LIMIT 500",
            (company_id, session_id, after),
        )
        return cursor.fetchall()


def issues(company_id):
    with get_connection() as source:
        cursor = source.cursor(dictionary=True)
        cursor.execute(
            "SELECT issue_id,session_id,kind,status,reason,created_at FROM buildwise_interior.issues WHERE company_id=%s",
            (company_id,),
        )
        return cursor.fetchall()
