"""어드민 전용 테이블 만들기 (팀 schema.py 대신 쓰는 실행기).

팀 backend/app/db/schema.py 는 팀 migrations 목록만 실행하므로 어드민 SQL 을 그 폴더에 넣어도 돌지 않는다.
그래서 어드민 테이블(admin_ 접두사)은 이 파일로 따로 만든다. 팀 테이블은 만들지도 바꾸지도 않는다.

    python -X utf8 -m app.admin.migrate            # 로컬 SQLite (팀 테이블 사본 + admin_ 테이블)
    python -X utf8 -m app.admin.migrate --mysql-sql # MySQL/TiDB 용 SQL 을 화면에 출력만 (실행하지 않음)

팀 DB 에 admin_ 테이블을 실제로 올리는 일은 팀 합의 뒤에 한다(추가방식_계획.md 7장).
"""

import argparse
import re

from app.admin import store


def mysql_sql() -> str:
    """admin_schema.sql(SQLite 문법)을 MySQL/TiDB 문법으로 바꾼다."""
    sql = store.ADMIN_SCHEMA.read_text(encoding="utf-8")
    sql = sql.replace(
        "INTEGER PRIMARY KEY AUTOINCREMENT", "BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT"
    )
    sql = sql.replace(
        "seq              INTEGER PRIMARY KEY", "seq              BIGINT UNSIGNED PRIMARY KEY"
    )
    sql = re.sub(r"\bINTEGER\b", "BIGINT", sql)
    sql = re.sub(r"\bREAL\b", "DOUBLE", sql)
    sql = re.sub(r"CREATE INDEX IF NOT EXISTS (\w+) ON (\w+)", r"CREATE INDEX \1 ON \2", sql)
    return sql


def main() -> None:
    parser = argparse.ArgumentParser(description="어드민 전용 테이블 만들기")
    parser.add_argument("--mysql-sql", action="store_true", help="MySQL/TiDB 용 SQL 을 출력만 한다")
    args = parser.parse_args()
    if args.mysql_sql:
        print(mysql_sql())
        return
    connection = store.connect()
    try:
        store.init_schema(connection)
    finally:
        connection.close()
    print(f"어드민 로컬 DB 준비 완료: {store.database_path()}")


if __name__ == "__main__":
    main()
