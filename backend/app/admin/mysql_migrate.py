"""어드민 MySQL migration 적용·되돌리기 실행기. 서버는 이 파일을 자동 실행하지 않는다.

    python -m app.admin.mysql_migrate --storefront pc             # 미리보기(기본, DB를 바꾸지 않음)
    python -m app.admin.mysql_migrate --storefront pc --apply     # 적용(여러 번 실행해도 같은 결과)
    python -m app.admin.mysql_migrate --storefront pc --check     # 지금 계정으로 VIEW를 읽을 수 있는지 확인
    python -m app.admin.mysql_migrate --storefront pc --rollback  # 되돌리기(어드민 표에 행이 있으면 거부)

연결 설정은 어드민 실행과 같다(PC: PARTS_MYSQL_*, 가구: INTERIOR_MYSQL_*). migration 전용 계정으로
적용했다면, 적용 뒤 어드민 실행 계정 설정으로 --check 를 한 번 더 돌린다. VIEW는 SQL SECURITY INVOKER
이므로 실행 계정에 팀 표 SELECT 권한이 있어야 한다. 팀 표는 만들거나 바꾸거나 지우지 않는다.
"""

import argparse
import re
import sys

from app.admin import store
from app.core.config import REPO_ROOT

SQL_ROOT = REPO_ROOT / "backend" / "app"
TARGETS = {
    "pc": (
        "dev_database",
        SQL_ROOT / "db" / "sql" / "migrations" / "020_admin_schema.sql",
        SQL_ROOT / "admin" / "sql" / "mysql" / "rollback" / "020_dev_database_admin_rollback.sql",
        (
            "accounts",
            "consultation_sessions",
            "consultation_messages",
            "parts",
            "reference_quotes",
            "reference_quote_items",
        ),
    ),
    "interior": (
        "buildwise_interior",
        SQL_ROOT / "db" / "sql" / "interior" / "migrations" / "009_admin_schema.sql",
        SQL_ROOT
        / "admin"
        / "sql"
        / "mysql"
        / "rollback"
        / "009_buildwise_interior_admin_rollback.sql",
        (
            "accounts",
            "consultation_sessions",
            "consultation_messages",
            "reference_quotes",
            "reference_quote_items",
            "catalog_items",
        ),
    ),
}

# dev b91abc7판(44표)에만 있던 표. 지금 migration에는 없다. FK 때문에 자식 표부터 지운다.
LEGACY_DROP_ORDER = (
    "admin_stock_ledger",
    "admin_purchase_orders",
    "admin_claims",
    "admin_sanctions",
    "admin_notifications",
    "admin_approvals",
    "admin_runs",
    "admin_rule_proposals",
    "admin_papers",
    "admin_new_products",
    "admin_abuse_hits",
    "admin_briefings",
    "admin_tasks",
)


def _strip_comment(line: str) -> str:
    """따옴표 밖의 `-- ` 줄 끝 주석을 뗀다."""
    quoted = False
    for i, char in enumerate(line):
        if char == "'":
            quoted = not quoted
        elif (
            not quoted and line.startswith("--", i) and (i + 2 == len(line) or line[i + 2] in " \t")
        ):
            return line[:i].rstrip()
    return line


def statements(sql: str) -> list[str]:
    """주석을 떼고 따옴표 밖의 ; 로 나눈다. 따옴표 안에 ; 가 있으면 안전하게 멈춘다."""
    text = "\n".join(_strip_comment(line) for line in sql.splitlines())
    parts, current, quoted = [], [], False
    for char in text:
        if char == "'":
            quoted = not quoted
        elif char == ";":
            if quoted:
                raise SystemExit(
                    "문자열 안에 ; 가 있어 문장을 안전하게 나눌 수 없습니다. 멈춥니다."
                )
            parts.append("".join(current))
            current = []
            continue
        current.append(char)
    parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def _check(stmts: list[str], database: str, allowed: str) -> None:
    pattern = re.compile(allowed.format(db=re.escape(database)), re.I)
    for stmt in stmts:
        if not pattern.match(stmt):
            raise SystemExit(f"허용하지 않은 문장이 있어 멈춥니다: {stmt.splitlines()[0][:80]}")


def _names(stmts: list[str], kind: str) -> list[str]:
    return [
        re.search(
            rf"{kind} (?:IF (?:NOT )?EXISTS |SQL SECURITY INVOKER VIEW )?\w+\.(\w+)", s
        ).group(1)
        for s in stmts
    ]


def _company_constant(storefront: str) -> int:
    if storefront == "interior":
        from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID

        return INTERIOR_COMPANY_ID
    from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID

    return SHOP_COMPANY_ID


def _has_rows(cursor, database: str, name: str) -> bool:
    cursor.execute(f"SELECT EXISTS(SELECT 1 FROM `{database}`.`{name}` LIMIT 1)")
    return bool(cursor.fetchone()[0])


def _check_views(cursor, database: str, view_names: list[str]) -> list[str]:
    """지금 연결 계정으로 VIEW를 실제로 읽어 본다. 읽지 못한 VIEW와 이유를 돌려준다."""
    from mysql.connector import Error as MySQLError

    failed = []
    for name in view_names:
        try:
            cursor.execute(f"SELECT 1 FROM `{database}`.`{name}` LIMIT 1")
            cursor.fetchall()
        except MySQLError as error:
            failed.append(f"{name}: {getattr(error, 'msg', type(error).__name__)}")
    return failed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="어드민 MySQL migration 적용·되돌리기")
    parser.add_argument("--storefront", choices=sorted(TARGETS), required=True)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true", help="migration 적용")
    action.add_argument("--check", action="store_true", help="VIEW 읽기 권한 확인")
    action.add_argument("--rollback", action="store_true", help="어드민 표·VIEW 되돌리기")
    parser.add_argument(
        "--allow-data-loss", action="store_true", help="행이 있는 어드민 표도 되돌리기(주의)"
    )
    parser.add_argument(
        "--drop-empty-legacy",
        action="store_true",
        help="옛 44표판 어드민 객체가 모두 비어 있으면 지우고 새로 적용",
    )
    args = parser.parse_args(argv)

    database, forward_path, rollback_path, team_tables = TARGETS[args.storefront]
    forward_text = forward_path.read_text(encoding="utf-8")
    forward = statements(forward_text)
    backward = statements(rollback_path.read_text(encoding="utf-8"))
    _check(
        forward,
        database,
        r"CREATE (?:TABLE IF NOT EXISTS {db}\.admin_\w+ \(|OR REPLACE SQL SECURITY INVOKER VIEW {db}\.admin_team_\w+ AS)",
    )
    _check(backward, database, r"DROP (?:VIEW|TABLE) IF EXISTS {db}\.admin_\w+$")
    tables = [s for s in forward if s.upper().startswith("CREATE TABLE")]
    views = [s for s in forward if s.upper().startswith("CREATE OR REPLACE")]
    table_names, view_names = _names(tables, "TABLE"), _names(views, "VIEW")

    company = _company_constant(args.storefront)
    if forward_text.count(f"company_id = {company}") < 3:
        raise SystemExit(
            f"VIEW의 회사 번호가 코드 상수({company})와 다릅니다. migration을 먼저 맞추세요."
        )

    store.set_storefront(args.storefront)
    store.set_mode("team")
    from mysql.connector import connect

    try:
        settings = store._mysql_settings()
    except ValueError as error:
        raise SystemExit(f"연결 설정을 쓸 수 없습니다: {error}") from error
    connection = connect(**settings)
    try:
        connection.autocommit = True
        cursor = connection.cursor()
        cursor.execute("SELECT DATABASE()")
        current = cursor.fetchone()[0]
        if current != database:
            raise SystemExit(f"연결 DB가 {database}가 아닙니다({current}). 멈춥니다.")
        cursor.execute(
            "SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s",
            (database,),
        )
        existing = dict(cursor.fetchall())
        missing_team = [t for t in team_tables if t not in existing]
        have = [t for t in table_names if t in existing]
        legacy = [t for t in LEGACY_DROP_ORDER if t in existing]
        legacy_copies = [v for v in view_names if existing.get(v) == "BASE TABLE"]
        print(
            f"[{database}] 어드민 표 {len(table_names)}개 중 이미 있음 {len(have)}개, VIEW {len(view_names)}개"
        )
        if legacy or legacy_copies:
            print(
                f"옛 44표판 객체 발견: 쓰지 않는 표 {len(legacy)}개, 실제 표로 된 옛 사본 {len(legacy_copies)}개"
            )

        if args.check:
            failed = _check_views(cursor, database, [v for v in view_names if v in existing])
            absent = [v for v in view_names if v not in existing]
            if failed or absent:
                raise SystemExit(
                    "VIEW 확인 실패: "
                    + "; ".join(failed + [f"{v}: 없음" for v in absent])
                    + " — 실행 계정에 팀 표 SELECT 권한을 주거나 --apply 를 먼저 하세요."
                )
            print(f"VIEW {len(view_names)}개를 지금 계정으로 읽을 수 있습니다.")
            return 0

        if args.rollback:
            filled = [
                n
                for n in table_names
                if existing.get(n) == "BASE TABLE" and _has_rows(cursor, database, n)
            ]
            if filled and not args.allow_data_loss:
                raise SystemExit(
                    f"행이 있는 어드민 표 {len(filled)}개({', '.join(filled[:5])})가 있어 되돌리기를 멈춥니다."
                )
            for stmt in backward:
                cursor.execute(stmt)
            print(f"되돌리기 완료: 문장 {len(backward)}개 실행. 팀 표는 건드리지 않았습니다.")
            if legacy:
                print(f"옛 44표판 표 {len(legacy)}개는 남겨 두었습니다: {', '.join(legacy)}")
            return 0

        if missing_team:
            raise SystemExit(f"VIEW가 읽을 팀 표가 없습니다: {', '.join(missing_team)}. 멈춥니다.")
        upgrade = bool(legacy or legacy_copies)
        if upgrade:
            # 옛판은 남기는 표도 사본 표에 FK를 건다. 부분 정리는 안전하지 않으므로
            # 어드민 객체가 모두 비어 있을 때만 옛 어드민 객체를 통째로 지우고 새로 만든다.
            old_objects = sorted(n for n in existing if n.startswith("admin_"))
            filled = [
                n
                for n in old_objects
                if existing[n] == "BASE TABLE" and _has_rows(cursor, database, n)
            ]
            if filled:
                raise SystemExit(
                    f"옛 44표판 어드민 표에 행이 있어 멈춥니다: {', '.join(filled[:8])}. "
                    "백업·확인 뒤 직접 정리하세요."
                )
            if not args.drop_empty_legacy:
                raise SystemExit(
                    f"옛 44표판 어드민 객체 {len(old_objects)}개가 비어 있습니다. "
                    "--drop-empty-legacy 를 붙이면 모두 지우고 새로 적용합니다."
                )
        if not args.apply:
            print(
                f"미리보기: 새로 만들 표 {len(table_names) - len(have)}개, 다시 만들 VIEW {len(view_names)}개"
                + (f", 먼저 지울 옛 어드민 객체 {len(old_objects)}개." if upgrade else ".")
            )
            print("DB는 바꾸지 않았습니다. 적용하려면 --apply 를 붙이세요.")
            return 0
        if upgrade:
            cursor.execute("SET SESSION foreign_key_checks = 0")
            try:
                for name in old_objects:
                    kind = "VIEW" if existing[name] == "VIEW" else "TABLE"
                    cursor.execute(f"DROP {kind} IF EXISTS `{database}`.`{name}`")
            finally:
                cursor.execute("SET SESSION foreign_key_checks = 1")
            print(f"옛 44표판 어드민 객체 {len(old_objects)}개를 지웠습니다(모두 빈 표).")
        for stmt in forward:
            cursor.execute(stmt)
        cursor.execute(
            "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s", (database,)
        )
        after = {row[0] for row in cursor.fetchall()}
        absent = [n for n in table_names + view_names if n not in after]
        if absent:
            raise SystemExit(f"적용 뒤에도 없는 객체가 있습니다: {', '.join(absent)}")
        failed = _check_views(cursor, database, view_names)
        if failed:
            raise SystemExit("적용은 됐지만 VIEW를 읽지 못합니다: " + "; ".join(failed))
        print(f"적용 완료: 표 {len(table_names)}개·VIEW {len(view_names)}개 확인, VIEW 읽기 확인.")
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
