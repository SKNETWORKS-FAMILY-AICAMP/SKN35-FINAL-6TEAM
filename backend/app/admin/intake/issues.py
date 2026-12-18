"""인증된 팀 티켓에서 연결된 상담 이슈의 처리 상태만 변경한다."""

from contextlib import closing

from app.admin import store
from app.db.connection import get_pooled_connection
from app.recorder.ops import ISSUE_ORDER

SOURCE_STATUS = {
    "NEW": "received",
    "CLASSIFIED": "classified",
    "IN_PROGRESS": "working",
    "DONE": "done",
}
TICKET_STATUS = {value: key for key, value in SOURCE_STATUS.items()}


class IssueConflict(Exception):
    pass


def sync_status(db, ticket_id, previous, status):
    company = store.current_company_id()
    domain = store.current_storefront()
    links = db.execute(
        """SELECT x.issue_id, m.session_id FROM admin_intake_issues x
           JOIN admin_tickets t ON t.ticket_id=x.ticket_id
           JOIN admin_team_session_map m ON m.company_id=x.company_id
             AND m.consultation_id=t.consultation_id
           WHERE x.storefront=? AND x.company_id=? AND x.ticket_id=?""",
        (domain, company, ticket_id),
    ).fetchall()
    if len(links) != 1:
        raise IssueConflict("상담 이슈 연결을 확인해 주세요.")
    scope = (company, links[0]["session_id"], links[0]["issue_id"])
    target = SOURCE_STATUS[status]
    prior_index = ISSUE_ORDER.index(SOURCE_STATUS[previous])
    if ISSUE_ORDER.index(target) < prior_index:
        raise IssueConflict("연결된 상담 이슈는 이전 상태로 되돌릴 수 없습니다.")

    def advance(source):
        table = "buildwise_interior.issues" if domain == "interior" else "dev_database.issues"
        where = "company_id=? AND session_id=? AND issue_id=?"
        row = source.execute(
            f"SELECT status FROM {table} WHERE {where} FOR UPDATE", scope
        ).fetchone()
        if row is None:
            raise IssueConflict("연결된 상담 이슈를 찾을 수 없습니다.")
        if row["status"] == target:
            return
        # 연동 전 처리한 티켓은 원본만 뒤처질 수 있다. 다른 경로에서 진행한 상태는 덮지 않는다.
        if ISSUE_ORDER.index(row["status"]) > prior_index:
            raise IssueConflict("상담 이슈 상태가 변경됐습니다. 원본 상태를 확인해 주세요.")
        source.execute(f"UPDATE {table} SET status=? WHERE {where}", (target, *scope))

    if store.is_mysql_backend(db):
        advance(db)
    else:
        # SQLite 사본은 별도 DB다. 원본 반영 후 로컬 커밋이 실패해도 같은 요청으로 복구한다.
        with closing(get_pooled_connection()) as connection:
            advance(store._MySQLStoreConnection(connection))
            connection.commit()
