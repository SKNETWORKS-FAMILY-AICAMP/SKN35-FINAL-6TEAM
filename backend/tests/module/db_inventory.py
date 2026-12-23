"""하드웨어·인테리어 DB 현황. 기존 저장값 SELECT만 수행합니다."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from db_flow import ReadOnlyConnection
from mysql.connector import Error as MySQLError

from app.db.connection import connection_settings, get_connection

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MYSQL_TESTS") != "1", reason="Blocked: 실제 DB 현황은 --with-db에서만 조회"
)
DOMAINS = ("hardware", "interior")


def _identifier(value):
    return "`" + value.replace("`", "``") + "`"


def _schema_inventory(connection, schema):
    with connection.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",
            (schema,),
        )
        if cursor.fetchone() is None:
            return {"schema": schema, "blocked": "스키마가 없거나 현재 계정으로 조회할 수 없음"}
        cursor.execute(
            "SELECT TABLE_NAME AS table_name FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA=%s AND TABLE_TYPE='BASE TABLE' ORDER BY TABLE_NAME",
            (schema,),
        )
        names = [r["table_name"] for r in cursor.fetchall()]
        tables = []
        for name in names:
            cursor.execute(
                "SELECT COUNT(*) AS n FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
                (schema, name),
            )
            columns = int(cursor.fetchone()["n"])
            cursor.execute(
                "SELECT COUNT(*) AS n FROM " + _identifier(schema) + "." + _identifier(name)
            )
            tables.append(
                {"table": name, "column_count": columns, "row_count": int(cursor.fetchone()["n"])}
            )
    return {
        "schema": schema,
        "table_count": len(tables),
        "total_columns": sum(t["column_count"] for t in tables),
        "total_rows": sum(t["row_count"] for t in tables),
        "tables": tables,
    }


@pytest.fixture(scope="module")
def inventory(request):
    report = {
        "started_at": datetime.now(UTC).isoformat(),
        "policy": "SELECT only; BASE TABLE; 현재값 기록. 고정 과거 개수와 비교하지 않음.",
        "schemas": {},
    }
    try:
        raw = get_connection()
    except (MySQLError, ValueError, OSError) as error:
        pytest.skip(f"Blocked: 기존 DB 연결 선행 조건 미충족 ({type(error).__name__})")
    try:
        connection = ReadOnlyConnection(raw)
        with connection.cursor(dictionary=True) as cursor:
            cursor.execute("SELECT DATABASE() AS schema_name")
            hardware = cursor.fetchone()["schema_name"]
        for domain, schema in (("hardware", hardware), ("interior", "buildwise_interior")):
            try:
                report["schemas"][domain] = _schema_inventory(connection, schema)
            except MySQLError as error:
                report["schemas"][domain] = {
                    "schema": schema,
                    "blocked": f"SELECT 선행 조건 미충족 (MySQL 오류 {error.errno})",
                }
    finally:
        raw.close()
        report["finished_at"] = datetime.now(UTC).isoformat()
        xml_path = request.config.getoption("xmlpath")
        if xml_path:
            destination = Path(xml_path).parent / "db_inventory.json"
            destination.write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    return report["schemas"]


def _current(inventory, domain, flow):
    data = inventory[domain]
    flow.begin(
        data["schema"],
        "현재 DB 현황 SELECT",
        inputs={"도메인": domain, "스키마": data["schema"], "범위": "BASE TABLE 전체"},
        mode="실제 DB 저장값 SELECT",
        exclusions="쓰기·수정·삭제·재적재·시험 데이터 없음. 개수 조회 완료는 데이터 내용의 정확성 판정이 아님.",
    )
    if data.get("blocked"):
        pytest.skip("Blocked: " + data["blocked"])
    return data


@pytest.mark.parametrize("domain", DOMAINS)
def test_schema_inventory_counts(inventory, domain, flow):
    data = _current(inventory, domain, flow)
    for field, key in (
        ("테이블 수", "table_count"),
        ("컬럼 수 합계", "total_columns"),
        ("데이터 건수 합계", "total_rows"),
    ):
        flow.count(field, data[key])


@pytest.mark.parametrize("domain", DOMAINS)
def test_table_column_counts(inventory, domain, flow):
    data = _current(inventory, domain, flow)
    for table in data["tables"]:
        flow.count(table["table"] + " 컬럼 수", table["column_count"])


@pytest.mark.parametrize("domain", DOMAINS)
def test_table_row_counts(inventory, domain, flow):
    data = _current(inventory, domain, flow)
    for table in data["tables"]:
        flow.count(table["table"] + " 데이터 건수", table["row_count"])


def test_existing_product_counts(inventory, flow):
    """부품 분류·이미지·전력 정보 및 호환 근거의 현재 건수만 기록한다."""
    schema = _current(inventory, "hardware", flow)["schema"]
    try:
        raw = get_connection()
        try:
            with ReadOnlyConnection(raw).cursor() as cursor:
                cursor.execute("SELECT DATABASE(), VERSION()")
                current, version = cursor.fetchone()
                flow.equal("active schema", schema, current)
                flow.equal("server version", True, bool(version))
                host = connection_settings()["host"].lower()
                server = "TiDB" if "tidb" in version.lower() else "MySQL"
                if host.endswith(".tidbcloud.com"):
                    flow.equal("configured server", "TiDB", server)
                elif host.endswith(".rds.amazonaws.com"):
                    flow.equal("configured server", "MySQL", server)
                for field, query in (
                    (
                        "parts_by_category",
                        "SELECT category, COUNT(*) FROM parts GROUP BY category",
                    ),
                    (
                        "compatibility_by_type",
                        "SELECT check_type, COUNT(*) FROM part_compatibility GROUP BY check_type",
                    ),
                ):
                    cursor.execute(query)
                    for key, count in cursor.fetchall():
                        flow.count(f"database.{field}.{key}", int(count))
                cursor.execute(
                    "SELECT COUNT(*), COUNT(NULLIF(TRIM(image_url), '')), "
                    "COUNT(CASE WHEN LOWER(image_url) LIKE '%placeholder%' THEN 1 END), "
                    "COUNT(power_draw_w) FROM parts"
                )
                total, images, placeholders, power = map(int, cursor.fetchone())
                for key, count in {
                    "total": total,
                    "image_missing": total - images,
                    "image_placeholder": placeholders,
                    "image_present": images - placeholders,
                    "power_null": total - power,
                    "power_present": power,
                }.items():
                    flow.count(f"database.parts_coverage.{key}", count)
        finally:
            raw.close()
    except (MySQLError, OSError) as error:
        pytest.skip(f"Blocked: 부품 현황 조회 불가 ({type(error).__name__})")
