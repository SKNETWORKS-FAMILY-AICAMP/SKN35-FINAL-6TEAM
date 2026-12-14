"""현재 PC·가구 상담 표를 어드민 화면용 형태로 연결한다.

- SQLite(로컬 시연): 팀 표를 읽어 로컬 사본(team_mirror)에 채운다.
- MySQL(팀 DB): 고객 대화를 복사하지 않는다. 어드민 VIEW(admin_team_*)가 팀 표를 직접 읽고,
  여기서는 상담 UUID → 숫자 번호 대응표(admin_team_session_map)와 처리 상태만 만든다.
"""

from app.admin import store
from app.admin.team_tables import TEAM_COLUMNS
from app.db.connection import get_connection


def _local_status(status):
    return "IN_PROGRESS" if status == "active" else "COMPLETED"


def sync(connection, company_id, plain, *, storefront="pc"):
    if store.is_mysql_backend(connection):
        return _sync_mysql(connection, company_id, storefront)
    return _sync_sqlite(connection, company_id, plain, storefront)


def _sync_mysql(connection, company_id, storefront):
    # 팀 DB에는 SELECT만 실행한다. 대화 내용은 읽지 않고 번호·상태·개수만 본다.
    source = get_connection()
    try:
        if storefront == "interior":
            source.database = "buildwise_interior"
        cursor = source.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM accounts WHERE company_id=%s AND role='customer'", (company_id,)
        )
        user_count = cursor.fetchone()[0]
        cursor.execute(
            "SELECT session_id, status FROM consultation_sessions WHERE company_id=%s ORDER BY created_at, session_id",
            (company_id,),
        )
        sessions = cursor.fetchall()
        cursor.execute(
            "SELECT COUNT(*) FROM consultation_messages WHERE company_id=%s", (company_id,)
        )
        message_count = cursor.fetchone()[0]
    finally:
        source.close()

    with store.transaction(connection):
        for session_id, status in sessions:
            consultation_id = _map_session(connection, company_id, session_id)
            connection.execute(
                "INSERT INTO admin_consultation_status(consultation_id,status,updated_at) VALUES(?,?,?) ON CONFLICT(consultation_id) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at",
                (consultation_id, _local_status(status), store.now()),
            )
    return {"users": user_count, "consultations": len(sessions), "messages": message_count}


def _map_session(connection, company_id, session_id, attempts=5):
    """상담 UUID에 숫자 번호를 준다. 번호는 (회사, 번호) 고유 키로 겹치지 않게 지킨다.

    잠금 읽기(FOR UPDATE)로 최신 값을 읽어 다른 프로세스와 순서를 맞추고,
    그래도 고유 키 충돌이 나면 다시 고른다.
    """
    from mysql.connector.errors import IntegrityError

    for _ in range(attempts):
        found = connection.execute(
            "SELECT consultation_id FROM admin_team_session_map WHERE company_id=? AND session_id=?"
            " FOR UPDATE",
            (company_id, session_id),
        ).fetchone()
        if found:
            return found[0]
        candidate = connection.execute(
            "SELECT COALESCE(MAX(consultation_id),0)+1 FROM admin_team_session_map WHERE company_id=?"
            " FOR UPDATE",
            (company_id,),
        ).fetchone()[0]
        try:
            connection.execute(
                "INSERT INTO admin_team_session_map VALUES(?,?,?)",
                (company_id, session_id, candidate),
            )
            return candidate
        except IntegrityError:
            continue  # 다른 프로세스가 같은 세션이나 같은 번호를 먼저 넣었다. 다시 읽는다.
    raise RuntimeError("상담 번호를 정하지 못했습니다. 잠시 뒤 다시 시도해 주세요.")


def _sync_sqlite(connection, company_id, plain, storefront):
    # RDS에는 SELECT만 실행한다. 인증된 회사 자료만 가져온다.
    source = get_connection()
    try:
        if storefront == "interior":
            source.database = "buildwise_interior"
        cursor = source.cursor()
        cursor.execute(
            "SELECT account_id, created_at FROM accounts WHERE company_id=%s", (company_id,)
        )
        accounts = cursor.fetchall()
        cursor.execute(
            "SELECT session_id, customer_id, status, requirements, created_at FROM consultation_sessions WHERE company_id=%s",
            (company_id,),
        )
        sessions = cursor.fetchall()
        cursor.execute(
            "SELECT message_id, session_id, role, content, created_at FROM consultation_messages WHERE company_id=%s",
            (company_id,),
        )
        messages = cursor.fetchall()
        snapshots = {}
        for table in () if storefront == "interior" else ("parts", "quotes", "quote_items"):
            columns = TEAM_COLUMNS[table]
            sql = f"SELECT {', '.join('t.' + c for c in columns)} FROM {table} t"
            args = ()
            if table == "quotes":
                sql += " JOIN accounts a ON a.account_id=t.user_id WHERE a.company_id=%s"
                args = (company_id,)
            elif table == "quote_items":
                sql += " JOIN quotes q ON q.quote_id=t.quote_id JOIN accounts a ON a.account_id=q.user_id WHERE a.company_id=%s"
                args = (company_id,)
            cursor.execute(sql, args)
            snapshots[table] = [tuple(plain(v) for v in row) for row in cursor.fetchall()]
    finally:
        source.close()

    connection.execute("""CREATE TABLE IF NOT EXISTS admin_team_session_map (
        company_id INTEGER NOT NULL, session_id TEXT NOT NULL,
        consultation_id INTEGER NOT NULL UNIQUE,
        PRIMARY KEY(company_id, session_id))""")
    counts = {"users": len(accounts), "consultations": len(sessions), "messages": len(messages)}
    with store.transaction(connection):
        for account_id, created in accounts:
            connection.execute(
                "INSERT INTO users(user_id,display_name,created_at) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET created_at=excluded.created_at",
                (account_id, f"고객 #{account_id}", plain(created)),
            )
        ids = {}
        for session_id, customer_id, status, requirements, created in sessions:
            found = connection.execute(
                "SELECT consultation_id FROM admin_team_session_map WHERE company_id=? AND session_id=?",
                (company_id, session_id),
            ).fetchone()
            if found:
                consultation_id = found[0]
            else:
                consultation_id = connection.execute(
                    "SELECT COALESCE(MAX(consultation_id),0)+1 FROM consultations"
                ).fetchone()[0]
                connection.execute(
                    "INSERT INTO admin_team_session_map VALUES(?,?,?)",
                    (company_id, session_id, consultation_id),
                )
            # 익명 상담은 상담별 음수 ID로 구별한다. 이름은 임의로 만들지 않는다.
            user_id = customer_id if customer_id is not None else -consultation_id
            display_name = f"고객 #{customer_id}" if customer_id is not None else "익명 고객"
            purpose = "가구 상담" if storefront == "interior" else "PC 상담"
            connection.execute(
                "INSERT INTO users(user_id,display_name,created_at) VALUES(?,?,?) ON CONFLICT(user_id) DO NOTHING",
                (user_id, display_name, plain(created)),
            )
            connection.execute(
                "INSERT INTO consultations VALUES(?,?,?,?,?) ON CONFLICT(consultation_id) DO UPDATE SET user_id=excluded.user_id,requirements=excluded.requirements",
                (
                    consultation_id,
                    user_id,
                    purpose,
                    plain(requirements) or "{}",
                    plain(created),
                ),
            )
            connection.execute(
                "INSERT INTO admin_consultation_status(consultation_id,status,updated_at) VALUES(?,?,?) ON CONFLICT(consultation_id) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at",
                (consultation_id, _local_status(status), store.now()),
            )
            ids[session_id] = consultation_id
        for message_id, session_id, role, content, created in messages:
            connection.execute(
                "INSERT INTO messages VALUES(?,?,?,?,?) ON CONFLICT(message_id) DO UPDATE SET content=excluded.content",
                (message_id, ids[session_id], role, content, plain(created)),
            )
        for table, rows in snapshots.items():
            columns = TEAM_COLUMNS[table]
            updates = ", ".join(f"{c}=excluded.{c}" for c in columns[1:])
            connection.executemany(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)}) ON CONFLICT({columns[0]}) DO UPDATE SET {updates}",
                rows,
            )
            counts[table] = len(rows)
    return counts
