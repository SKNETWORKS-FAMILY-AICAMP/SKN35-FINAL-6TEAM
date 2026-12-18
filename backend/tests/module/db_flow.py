"""현재 DB의 기존 부품을 SELECT로 대조합니다. 테스트 행 생성·수정은 하지 않습니다."""

import os

import pytest
from mysql.connector import Error as MySQLError

from app.db.catalog import list_compatibility, list_parts
from app.db.connection import get_connection
from app.domains.hardware.check_assembly import check_catalog_assembly
from app.domains.hardware.ingestion.common import DATA, read_json, read_specs

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MYSQL_TESTS") != "1", reason="실제 DB 연결은 --with-db에서만 실행"
)


class ReadOnlyCursor:
    """이 테스트의 cursor 경계에서 SELECT 외 문장을 거부합니다."""

    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, operation, params=None, **kwargs):
        if (
            not isinstance(operation, str)
            or not operation.strip()
            or operation.lstrip().split(None, 1)[0].upper() != "SELECT"
            or ";" in operation.rstrip().rstrip(";")
        ):
            raise AssertionError("모듈 DB 검사는 SELECT만 허용합니다.")
        return self.cursor.execute(operation, params, **kwargs)

    def executemany(self, *args, **kwargs):
        raise AssertionError("모듈 DB 검사에서 일괄 쓰기를 허용하지 않습니다.")

    def callproc(self, *args, **kwargs):
        raise AssertionError("모듈 DB 검사에서 프로시저를 호출하지 않습니다.")

    def __enter__(self):
        self.cursor.__enter__()
        return self

    def __exit__(self, *args):
        return self.cursor.__exit__(*args)

    def __getattr__(self, name):
        return getattr(self.cursor, name)


class ReadOnlyConnection:
    def __init__(self, connection):
        self.connection = connection

    def cursor(self, *args, **kwargs):
        return ReadOnlyCursor(self.connection.cursor(*args, **kwargs))

    def commit(self):
        raise AssertionError("모듈 DB 검사에서 commit을 허용하지 않습니다.")


@pytest.fixture
def db(flow):
    flow.begin(
        "기존 DB 연결 설정",
        "app.db.connection.get_connection",
        inputs={"설정 출처": "기존 .env/환경변수 (실제 값 미기록)"},
        mode="실제 개발 DB 연결",
        exclusions="SELECT만 허용. 설정·서버·스키마 변경 없음. 접속 실패는 검증 선행 조건 미충족",
    )
    try:
        connection = get_connection()
    except MySQLError as error:
        pytest.skip(
            f"Blocked: 기존 DB 접속 선행 조건 미충족 (MySQL 오류 {error.errno}); PK 조회 미도달"
        )
    try:
        flow.equal("autocommit 비활성", False, connection.autocommit)
        yield ReadOnlyConnection(connection)
    finally:
        try:
            connection.rollback()
        finally:
            connection.close()


def test_part_pk_to_catalog_returns_database_fields(db, flow):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT part_id,category,brand,name,model_number,specs,current_price,"
            "stock_quantity,power_draw_w,image_url "
            "FROM parts ORDER BY part_id LIMIT 1"
        )
        expected = cursor.fetchone()
    if expected is None:
        pytest.fail("실제 카탈로그가 비어 있습니다. 조회 연결을 검증할 수 없습니다.")
    part_id = expected["part_id"]
    flow.begin(
        "부품 PK 선택",
        "app.db.catalog.list_parts",
        inputs={"part_ids": [part_id], "category": expected["category"]},
        mode="실제 조회 모듈 + 실제 개발 DB / SELECT만 수행",
        exclusions="상품 조회 경로이며 판매 재고·가격의 최신성 보장·기업 권한은 별도",
    )
    rows = list_parts(db, part_ids=[part_id], category=expected["category"])
    flow.equal("해당 PK 반환 건수", 1, len(rows))
    for key, value in expected.items():
        if key == "specs":
            value = read_specs(value)
        flow.equal(key, value, rows[0][key])
    flow.equal("가격 통화", "KRW", rows[0]["currency"])
    flow.equal("specs JSON 구조", "dict", type(rows[0]["specs"]).__name__)


@pytest.mark.parametrize(
    "category", ["cpu", "motherboard", "ram", "gpu", "storage", "psu", "case", "cooler"]
)
def test_existing_category_and_pk_filters_preserve_database_rows(db, flow, category):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT part_id,category,brand,name,current_price,stock_quantity "
            "FROM parts WHERE category=%s ORDER BY part_id LIMIT 3",
            (category,),
        )
        expected = cursor.fetchall()
    if not expected:
        pytest.skip(f"Blocked: 기존 {category} 자료가 없어 분류 필터 대조 불가")
    ids = [row["part_id"] for row in expected]
    flow.begin(
        "기존 분류별 PK 선택",
        "app.db.catalog.list_parts",
        inputs={"category": category, "part_ids": ids},
        mode="실제 조회 함수 + 기존 DB SELECT",
        exclusions="분류별 최대3개 표본. 전체 상품 검증·최신 가격 보장은 별도",
    )
    actual = list_parts(db, category=category, part_ids=list(reversed(ids)))
    flow.equal("반환 PK와 정렬", ids, [row["part_id"] for row in actual])
    for original, returned in zip(expected, actual, strict=True):
        for field, value in original.items():
            flow.equal(f"PK {original['part_id']} / {field}", value, returned[field])


def test_existing_pk_selection_deduplicates_and_rejects_wrong_category(db, flow):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT part_id,category FROM parts ORDER BY part_id LIMIT 1")
        original = cursor.fetchone()
        cursor.execute("SELECT COALESCE(MAX(part_id),0) AS maximum FROM parts")
        absent_id = int(cursor.fetchone()["maximum"]) + 1
        cursor.execute(
            "SELECT category FROM parts WHERE category<>%s ORDER BY part_id LIMIT 1",
            (original["category"],) if original else ("",),
        )
        other = cursor.fetchone()
    if original is None or other is None:
        pytest.skip("Blocked: 기존 부품과 다른 분류 자료가 필요함")
    if absent_id > 2**64 - 1:
        pytest.skip("Blocked: 부재 PK를 표현할 수 없음")
    part_id = original["part_id"]
    flow.begin(
        "중복·없는 PK·불일치 분류 입력",
        "app.db.catalog.list_parts",
        inputs={
            "existing_id": part_id,
            "absent_id": absent_id,
            "wrong_category": other["category"],
        },
        mode="실제 조회 함수 + 기존 DB SELECT",
        exclusions="신규 PK 발급·저장 검증 아님. 기존 자료 변경 없음",
    )
    rows = list_parts(db, part_ids=[part_id, part_id, absent_id])
    flow.equal("중복 제거·부재 PK 제외", [part_id], [row["part_id"] for row in rows])
    flow.equal("빈 PK 선택", [], list_parts(db, part_ids=[]))
    flow.equal(
        "분류와 PK 교차 필터",
        [],
        list_parts(db, category=other["category"], part_ids=[part_id]),
    )


def test_absent_part_pk_to_lookup_and_validator_returns_expected_error(db, flow):
    with db.cursor() as cursor:
        cursor.execute("SELECT COALESCE(MAX(part_id),0) FROM parts")
        absent_id = int(cursor.fetchone()[0]) + 1
    if absent_id > 2**64 - 1:
        pytest.fail("테스트용 부재 PK를 생성할 수 없습니다.")
    flow.begin(
        "DB 최대 PK 이후의 부재 ID",
        "app.db.catalog.list_parts",
        inputs={"part_ids": [absent_id]},
        mode="실제 조회 모듈 + 실제 DB / SELECT만 수행",
        exclusions="접속·타임아웃 오류는 기대 오류가 아님. 테스트 중 해당 ID 동시 삽입 금지",
    )
    rows = list_parts(db, part_ids=[absent_id])
    flow.equal("실제 DB에서 부재 확인", [], rows)
    flow.begin(
        "없는 상품 PK·수량",
        "check_catalog_assembly",
        inputs={"selection": {absent_id: 1}},
        mode="실제 검증 서비스 + 실제 DB",
        exclusions="없는 상품을 삽입하지 않으며 네트워크/권한 오류는 누락 ID 통과로 취급하지 않음",
    )
    with pytest.raises(ValueError, match="DB에 없는 부품 ID") as caught:
        check_catalog_assembly(db, selection={absent_id: 1})
    flow.equal("누락 ID 오류 원문", f"DB에 없는 부품 ID: [{absent_id}]", str(caught.value))


def test_compatibility_pk_to_source_preserves_evidence(db, flow):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT compatibility_id,part_a_id,part_b_id,check_type,support_status,"
            "bios_scope,min_bios_version,conditions FROM part_compatibility "
            "ORDER BY compatibility_id LIMIT 1"
        )
        original = cursor.fetchone()
    if original is None:
        pytest.skip("Blocked: 기존 호환 근거 자료가 없어 원본 대조를 시작할 수 없음")
    conditions = read_specs(original["conditions"])
    key = conditions.get("_record_key")
    records = read_json(DATA / "docyx_compatibility.json")["records"]
    source = next((row for row in records if row["record_key"] == key), None)
    if source is None:
        pytest.skip("Blocked: 선택한 기존 근거에 대응하는 고정 원본 자료가 없음")
    flow.begin(
        "원문 근거",
        "DB 조회",
        inputs={
            "compatibility_id": original["compatibility_id"],
            "part_ids": [original["part_a_id"], original["part_b_id"]],
        },
        mode="실제 DB SELECT + 기존 원본 파일",
        exclusions="테스트 행 생성·수정 없음. 기업 권한·모든 근거 전수 검사는 별도",
    )
    rows = list_compatibility(db, part_ids=[original["part_a_id"], original["part_b_id"]])
    actual = next(
        (row for row in rows if row["compatibility_id"] == original["compatibility_id"]), None
    )
    assert actual is not None, "조회 모듈이 선택한 기존 호환 근거 ID를 반환하지 않음"
    flow.equal("근거 ID", original["compatibility_id"], actual["compatibility_id"])
    flow.equal("원문 URL", source["source_url"], actual["source_url"])
    flow.equal("발행처", source["source_publisher"], actual["source_publisher"])
    flow.equal("조건", conditions, actual["conditions"])
    for field in (
        "part_a_id",
        "part_b_id",
        "check_type",
        "support_status",
        "bios_scope",
        "min_bios_version",
    ):
        flow.equal(field, original[field], actual[field])


def test_existing_compatibility_pair_filter_matches_database_ids(db, flow):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT part_a_id,part_b_id FROM part_compatibility ORDER BY compatibility_id LIMIT 1"
        )
        pair = cursor.fetchone()
        if pair is None:
            pytest.skip("Blocked: 기존 호환 근거 없음")
        ids = list(dict.fromkeys([pair["part_a_id"], pair["part_b_id"]]))
        if len(ids) != 2:
            pytest.skip("Blocked: 서로 다른 두 부품의 기존 근거가 필요함")
        cursor.execute(
            "SELECT compatibility_id FROM part_compatibility "
            "WHERE part_a_id IN (%s,%s) AND part_b_id IN (%s,%s) "
            "ORDER BY compatibility_id",
            (*ids, *ids),
        )
        expected = [row["compatibility_id"] for row in cursor.fetchall()]
    flow.begin(
        "기존 부품 쌍·중복 PK 입력",
        "app.db.catalog.list_compatibility",
        inputs={"part_ids": ids},
        mode="실제 조회 함수 + 기존 DB SELECT",
        exclusions="선택한 쌍의 필터·정렬 검사. 모든 조합의 호환 정확성 평가는 별도",
    )
    actual = list_compatibility(db, part_ids=[ids[1], ids[0], ids[0]])
    flow.equal("선택 쌍의 근거 ID·정렬", expected, [r["compatibility_id"] for r in actual])
    flow.equal("빈 부품 선택", [], list_compatibility(db, part_ids=[]))
    flow.equal("한 부품 선택", [], list_compatibility(db, part_ids=[ids[0]]))


def test_candidate_api_matches_saved_price(db, flow, monkeypatch):
    """상담 저장 없이 기존 판매점 상품을 후보 API에서 조회한다."""
    from fastapi.testclient import TestClient

    from app.domains.hardware.pc_consultation import designer, parts_db, service
    from app.main import create_app
    from tests.domains.hardware_workflow.test_pc_consult_api import SURVEY

    class Snapshot:
        cursor = db.cursor

        def close(self):
            # db fixture owns the shared read-only snapshot.
            pass

    monkeypatch.setenv("BUILDWISE_RECORDER", "off")
    monkeypatch.setattr(parts_db, "get_connection", Snapshot)
    monkeypatch.setattr(designer, "enabled", lambda: False)
    # Only the candidate API, SQL and returned prices are under test.
    monkeypatch.setattr(
        service,
        "plan",
        lambda survey: (
            survey.update(_design={"reasons": {"storage": "신규 저장장치"}, "documents": []})
            or {
                "steps": ["storage"],
                "reasons": {},
                "allocations": {"storage": survey["budget"]},
                "criteria": [],
            }
        ),
    )
    monkeypatch.setattr(designer, "recommend", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        designer,
        "assess",
        lambda survey, role, rows, original, **kwargs: [
            (True, "상품 ID와 가격 비교용 입력", []) for _ in rows
        ],
    )
    survey_input = {**SURVEY, "mode": "new", "owned": {}, "problems": []}
    client = TestClient(create_app())
    try:
        prefix = "/api/pc-consult/sessions"
        session = client.post(prefix, headers={"X-Buildwise-Customer-Session": "guest"})
        assert session.status_code == 201
        url = prefix + "/" + session.json()["session_id"]
        assert client.post(url + "/plan", json={"survey": survey_input}).status_code == 200
        response = client.post(
            url + "/candidates",
            json={"survey": survey_input, "selected": {}, "category": "storage", "budget": 200000},
        )
        assert response.status_code == 200
        payload = response.json()
        candidates = payload["passed"] + payload["needsReview"]
        if not candidates:
            pytest.skip("Blocked: 예산 안에서 비교할 저장장치 후보 없음")
        part = candidates[0]["part"]
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT part_id, current_price FROM parts WHERE part_id=%s AND category=%s",
                (part["part_id"], "storage"),
            )
            saved = cursor.fetchone()
        assert saved is not None
        flow.begin(
            "저장장치 후보 API",
            "기존 상품 SELECT",
            inputs={"budget": 200000},
            mode="FastAPI TestClient + SELECT",
            exclusions="설계 입력 고정, 추천 순위·상담 기록 저장·구매·외부 AI 호출 제외",
        )
        flow.equal("상품 ID", saved[0], part["part_id"])
        flow.equal("현재 가격", int(saved[1]), part["current_price"])
    finally:
        client.close()


@pytest.mark.parametrize("scenario", ["supported", "missing", "lower", "no_evidence"])
def test_saved_cpu_pair_assembly(db, flow, scenario):
    """조립 검증 모듈의 판정과 DB의 근거 ID를 비교한다. HTTP 응답은 별도이다."""
    with db.cursor(dictionary=True) as cursor:
        if scenario == "no_evidence":
            cursor.execute(
                "SELECT b.part_id AS part_a_id, c.part_id AS part_b_id FROM parts b "
                "JOIN parts c ON c.category='cpu' AND b.specs->>'$.socket'=c.specs->>'$.socket' "
                "WHERE b.category='motherboard' AND NOT EXISTS (SELECT 1 FROM part_compatibility k "
                "WHERE k.part_a_id=b.part_id AND k.part_b_id=c.part_id AND k.check_type='CPU_SUPPORT') "
                "ORDER BY b.part_id,c.part_id LIMIT 1"
            )
        else:
            condition = (
                "support_status='SUPPORTED' AND bios_scope='ALL'"
                if scenario == "supported"
                else "bios_scope='MIN_VERSION' AND min_bios_version REGEXP '^[0-9]{4}$' "
                "AND min_bios_version>'0001'"
            )
            cursor.execute(
                "SELECT compatibility_id, part_a_id, part_b_id, min_bios_version "
                "FROM part_compatibility WHERE check_type='CPU_SUPPORT' AND "
                + condition
                + " ORDER BY compatibility_id LIMIT 1"
            )
        pair = cursor.fetchone()
    if not pair:
        pytest.skip("Blocked: 해당 조건의 기존 CPU·메인보드 조합 없음")
    selected = {pair["part_a_id"]: 1, pair["part_b_id"]: 1}
    bios = f"{int(pair['min_bios_version']) - 1:04d}" if scenario == "lower" else None
    report = check_catalog_assembly(db, selection=selected, bios_version=bios)
    check = next(c for c in report["checks"] if c["check_type"] == "CPU_SUPPORT")
    flow.begin(
        "CPU 지원 근거",
        "조립 검증",
        inputs={"scenario": scenario, "bios": bios},
        mode="기존 DB SELECT + 조립 검증 함수",
        exclusions="HTTP 응답 및 주문 승인 제외",
    )
    expected = () if scenario == "no_evidence" else (pair["compatibility_id"],)
    flow.equal("근거 ID", expected, check["compatibility_ids"])
    verdict = {"supported": "PASS", "no_evidence": "UNKNOWN"}.get(scenario, "CONDITIONAL")
    flow.equal("지원 판정", verdict, check["result"])
    if scenario in ("missing", "lower"):
        flow.equal("최소 BIOS 안내", True, pair["min_bios_version"] in check["reason"])
