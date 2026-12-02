from contextlib import ExitStack, closing
from unittest.mock import Mock

import pytest
from mysql.connector import InterfaceError

from app.db import connection


@pytest.fixture
def connect(monkeypatch):
    monkeypatch.setattr(connection, "_idle_connections", [])
    monkeypatch.setattr(connection, "_pool_settings", None)
    monkeypatch.setattr(connection, "connection_settings", lambda: {"autocommit": False})
    driver = Mock(side_effect=lambda **settings: Mock(**settings))
    monkeypatch.setattr(connection.mysql.connector, "connect", driver)
    return driver


def test_checkouts_do_not_share_a_connection_until_reset_and_returned(connect):
    first = connection.get_pooled_connection()
    physical = first._connection
    with closing(connection.get_pooled_connection()) as second:
        assert second._connection is not physical
    physical.cmd_reset_connection.assert_not_called()

    first.close()
    first.close()
    physical.cmd_reset_connection.assert_called_once_with()
    with closing(connection.get_pooled_connection()) as reused:
        assert reused._connection is physical
        assert reused.autocommit is False
        physical.ping.assert_called_once_with()
    assert connect.call_count == 2


def test_connections_above_the_idle_limit_are_closed(connect, monkeypatch):
    monkeypatch.setattr(connection, "_MAX_IDLE_CONNECTIONS", 1)
    with ExitStack() as checkout:
        overflow = checkout.enter_context(closing(connection.get_pooled_connection()))._connection
        retained = checkout.enter_context(closing(connection.get_pooled_connection()))._connection

    overflow.close.assert_called_once_with()
    retained.close.assert_not_called()
    with closing(connection.get_pooled_connection()) as borrowed:
        assert borrowed._connection is retained
    assert connect.call_count == 2


def test_a_stale_connection_is_replaced(connect):
    with closing(connection.get_pooled_connection()) as borrowed:
        stale = borrowed._connection
    stale.ping.side_effect = InterfaceError("expired")
    with closing(connection.get_pooled_connection()) as replacement:
        assert replacement._connection is not stale
    stale.close.assert_called_once_with()
    assert connect.call_count == 2


def test_failed_session_reset_discards_connection(connect):
    with closing(connection.get_pooled_connection()) as borrowed:
        failed = borrowed._connection
        failed.cmd_reset_connection.side_effect = InterfaceError("connection failed")
    failed.close.assert_called_once_with()
    with closing(connection.get_pooled_connection()) as replacement:
        assert replacement._connection is not failed
    assert connect.call_count == 2


def test_changed_settings_retire_idle_and_checked_out_connections(connect, monkeypatch):
    with closing(connection.get_pooled_connection()) as active:
        previous = active._connection
        with closing(connection.get_pooled_connection()) as idle:
            retired = idle._connection
        monkeypatch.setattr(connection, "connection_settings", lambda: {"autocommit": True})
        with closing(connection.get_pooled_connection()) as replacement:
            assert replacement.autocommit is True
        retired.close.assert_called_once_with()
    previous.close.assert_called_once_with()
    assert connect.call_count == 3
