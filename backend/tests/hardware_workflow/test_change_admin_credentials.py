import sys
from unittest.mock import MagicMock

import pytest
from mysql.connector import IntegrityError, errorcode

from app.db import change_admin_credentials as change


@pytest.fixture
def database(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = (42,)
    cursor.rowcount = 1
    monkeypatch.setattr(change, "get_connection", lambda: connection)
    return connection, cursor


@pytest.mark.parametrize(
    ("domain", "schema", "company", "category", "new_login"),
    [
        ("pc", "dev_database", 1, "hardware", None),
        ("interior", "buildwise_interior", 2026113001, "interior", "test-renamed"),
    ],
)
def test_changes_only_the_selected_admin(
    database, monkeypatch, domain, schema, company, category, new_login
):
    connection, cursor = database
    hash_password = MagicMock(return_value="fixture-scrypt-hash")
    monkeypatch.setattr(change, "hash_password", hash_password)
    change.change_credentials(domain, "test-admin", "test-only password", new_login_id=new_login)

    selection, update = [call.args for call in cursor.execute.call_args_list]
    assert f"FROM {schema}.accounts" in selection[0]
    assert f"JOIN {schema}.companies" in selection[0]
    assert "CAST(a.role AS BINARY)='admin'" in selection[0]
    assert "FOR UPDATE" in selection[0]
    assert selection[1] == (company, "test-admin", category)
    assert f"UPDATE {schema}.accounts SET login_id=%s,password_hash=%s" in update[0]
    assert "WHERE company_id=%s AND account_id=%s" in update[0]
    assert update[1] == (new_login or "test-admin", "fixture-scrypt-hash", company, 42)
    hash_password.assert_called_once_with("test-only password")
    connection.start_transaction.assert_called_once()
    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()


def test_missing_admin_is_not_updated(database, monkeypatch):
    connection, cursor = database
    cursor.fetchone.return_value = None
    monkeypatch.setattr(change, "hash_password", lambda password: "fixture-hash")
    with pytest.raises(ValueError, match="관리자 계정을 찾을 수 없습니다"):
        change.change_credentials("pc", "test-admin", "test-only password")
    cursor.execute.assert_called_once()
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()


def test_duplicate_id_rolls_back_without_printing_secrets(database, monkeypatch, capsys):
    connection, cursor = database
    cursor.execute.side_effect = [
        None,
        IntegrityError(msg="raw database message", errno=errorcode.ER_DUP_ENTRY),
    ]
    monkeypatch.setattr(change, "hash_password", lambda password: "fixture-hash")
    password = "test-only password"
    prompt = MagicMock(side_effect=[password, password])
    monkeypatch.setattr(change, "getpass", prompt)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "change_admin_credentials",
            "--domain",
            "pc",
            "--login-id",
            "test-admin",
            "--new-login-id",
            "duplicate",
        ],
    )

    assert change.main() == 1
    assert prompt.call_count == 2
    output = capsys.readouterr()
    assert "변경할 아이디가 이미 등록" in output.err
    assert password not in output.err + output.out
    assert "raw database message" not in output.err + output.out
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()


@pytest.mark.parametrize("password", ["too short", "x" * 257])
def test_password_length_fails_before_connecting(database, password):
    connection, _ = database
    with pytest.raises(ValueError, match="비밀번호는 12~256자"):
        change.change_credentials("interior", "test-admin", password)
    connection.start_transaction.assert_not_called()
