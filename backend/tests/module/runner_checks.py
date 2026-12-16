"""실행 범위와 DB 읽기 제한이 잘못된 대상을 실행하지 않는지 확인합니다."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from db_flow import ReadOnlyConnection, ReadOnlyCursor
from run import MYSQL_READ, build_targets
from runtime import pytest_node_from_command, validate_project_layout


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO parts VALUES (1)",
        "UPDATE parts SET name='x'",
        "DELETE FROM parts",
        "CREATE TABLE x (id INT)",
        "CALL update_parts()",
        "SET autocommit=1",
    ],
)
def test_module_cursor_rejects_non_select(sql):
    cursor = Mock()
    with pytest.raises(AssertionError, match="SELECT"):
        ReadOnlyCursor(cursor).execute(sql)
    cursor.execute.assert_not_called()


def test_module_cursor_preserves_select_parameters():
    cursor = Mock()
    ReadOnlyCursor(cursor).execute("SELECT part_id FROM parts WHERE part_id=%s", (156,))
    cursor.execute.assert_called_once_with("SELECT part_id FROM parts WHERE part_id=%s", (156,))


def test_module_connection_cannot_commit():
    connection = Mock()
    with pytest.raises(AssertionError, match="commit"):
        ReadOnlyConnection(connection).commit()
    connection.commit.assert_not_called()


def test_mysql_registration_requires_readonly_node():
    root = Path(__file__).resolve().parents[3]
    entry = {"testPath": "backend/tests/domains/hardware_data/test_mysql.py"}
    with pytest.raises(ValueError, match="SELECT"):
        build_targets(root, [entry])
    entry["testNodes"] = [MYSQL_READ]
    targets = build_targets(root, [entry])
    assert len(targets) == 1
    assert targets[0].endswith("::" + MYSQL_READ)


def test_mismatched_checkout_stops_before_test_execution(tmp_path):
    with pytest.raises(RuntimeError, match="체크아웃"):
        validate_project_layout(tmp_path, tmp_path / "other" / "backend" / "tests")


@pytest.mark.parametrize(
    "command",
    [
        'python -m pytest "backend/tests/module/db_flow.py::test_part_pk_to_catalog_returns_database_fields" -q',
        "pytest.main(['backend/tests/module/db_flow.py::test_part_pk_to_catalog_returns_database_fields','-q'])",
        'pytest.main(["backend/tests/module/db_flow.py::test_part_pk_to_catalog_returns_database_fields"])',
    ],
)
def test_embedded_pytest_commands_preserve_exact_node(command):
    assert (
        pytest_node_from_command(command)
        == "backend/tests/module/db_flow.py::test_part_pk_to_catalog_returns_database_fields"
    )
