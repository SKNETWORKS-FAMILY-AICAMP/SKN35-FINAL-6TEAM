from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.admin import store
from app.admin.security import current_staff, get_db
from app.admin.server import build


@pytest.mark.parametrize("kind", ["catalog", "purchases"])
def test_interior_records_use_mysql_cursor(kind):
    app = build()
    driver = Mock()
    cursor = driver.cursor.return_value
    cursor.fetchall.return_value = [{"payload": '{"source_id":"qa-1"}'}]
    app.dependency_overrides[get_db] = lambda: store._MySQLStoreConnection(driver)
    app.dependency_overrides[current_staff] = lambda: {"role": "ADMIN"}

    response = TestClient(app).get(f"/api/admin/interior/{kind}?storefront=interior")

    assert response.status_code == 200
    assert response.json() == [{"source_id": "qa-1"}]
    assert cursor.execute.call_args.args[1] == (2026113001, kind)


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("GET", "/api/auth/me", 401),
        ("POST", "/api/auth/logout", 204),
        ("GET", "/api/admin/work/quotes?view=payments", 401),
    ],
)
def test_logged_out_request_does_not_open_store(monkeypatch, method, path, expected):
    app = build()

    def unexpected_connection():
        pytest.fail("직원 세션 쿠키가 없는 요청이 저장소를 열었습니다.")

    monkeypatch.setattr(store, "connect", unexpected_connection)
    separator = "&" if "?" in path else "?"
    response = TestClient(app).request(method, f"{path}{separator}storefront=interior")
    assert response.status_code == expected


def test_demo_staff_cannot_read_team_payments():
    app = build()
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[current_staff] = lambda: {"role": "ADMIN"}
    response = TestClient(app).get("/api/admin/work/quotes?view=payments&mode=demo")
    assert response.status_code == 403
