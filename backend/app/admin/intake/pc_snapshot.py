"""현재 PC 상담 표의 읽기 전용 스냅샷을 로컬 화면용 형태로 변환한다."""

from app.admin import store
from app.admin.team_tables import TEAM_COLUMNS
from app.db.connection import get_connection


def sync(connection, company_id, plain, *, storefront="pc"):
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

    if not store.is_mysql_backend(connection):
        connection.execute("""CREATE TABLE IF NOT EXISTS admin_team_session_map (
            company_id INTEGER NOT NULL, session_id TEXT NOT NULL,
            consultation_id INTEGER NOT NULL UNIQUE,
            PRIMARY KEY(company_id, session_id))""")
    counts = {"users": len(accounts), "consultations": len(sessions), "messages": len(messages)}
    with store.transaction(connection):
        for account_id, created in accounts:
            if store.is_mysql_backend(connection):
                connection.execute(
                    """INSERT INTO users(company_id,storefront,user_id,display_name,created_at)
                       VALUES(?,?,?,?,?) ON CONFLICT(company_id,storefront,user_id)
                       DO UPDATE SET created_at=excluded.created_at""",
                    (company_id, storefront, account_id, f"고객 #{account_id}", plain(created)),
                )
            else:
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
                max_sql = (
                    "SELECT COALESCE(MAX(consultation_id),0)+1 FROM consultations WHERE company_id=? AND storefront=?"
                    if store.is_mysql_backend(connection)
                    else "SELECT COALESCE(MAX(consultation_id),0)+1 FROM consultations"
                )
                max_params = (company_id, storefront) if store.is_mysql_backend(connection) else ()
                consultation_id = connection.execute(max_sql, max_params).fetchone()[0]
                connection.execute(
                    "INSERT INTO admin_team_session_map VALUES(?,?,?)",
                    (company_id, session_id, consultation_id),
                )
            # 익명 상담은 상담별 음수 ID로 구별한다. 이름은 임의로 만들지 않는다.
            user_id = customer_id if customer_id is not None else -consultation_id
            display_name = f"고객 #{customer_id}" if customer_id is not None else "익명 고객"
            purpose = "가구 상담" if storefront == "interior" else "PC 상담"
            if store.is_mysql_backend(connection):
                connection.execute(
                    """INSERT INTO users(company_id,storefront,user_id,display_name,created_at)
                       VALUES(?,?,?,?,?) ON CONFLICT(company_id,storefront,user_id) DO NOTHING""",
                    (company_id, storefront, user_id, display_name, plain(created)),
                )
                connection.execute(
                    """INSERT INTO consultations
                       (company_id,storefront,consultation_id,user_id,purpose,requirements,created_at)
                       VALUES(?,?,?,?,?,?,?) ON CONFLICT(company_id,storefront,consultation_id)
                       DO UPDATE SET user_id=excluded.user_id,requirements=excluded.requirements""",
                    (
                        company_id,
                        storefront,
                        consultation_id,
                        user_id,
                        purpose,
                        plain(requirements) or "{}",
                        plain(created),
                    ),
                )
            else:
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
            local_status = "IN_PROGRESS" if status == "active" else "COMPLETED"
            connection.execute(
                "INSERT INTO admin_consultation_status(consultation_id,status,updated_at) VALUES(?,?,?) ON CONFLICT(consultation_id) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at",
                (consultation_id, local_status, store.now()),
            )
            ids[session_id] = consultation_id
        for message_id, session_id, role, content, created in messages:
            if store.is_mysql_backend(connection):
                connection.execute(
                    """INSERT INTO messages
                       (company_id,storefront,message_id,consultation_id,role,content,created_at)
                       VALUES(?,?,?,?,?,?,?) ON CONFLICT(company_id,storefront,message_id)
                       DO UPDATE SET content=excluded.content""",
                    (
                        company_id,
                        storefront,
                        message_id,
                        ids[session_id],
                        role,
                        content,
                        plain(created),
                    ),
                )
            else:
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
