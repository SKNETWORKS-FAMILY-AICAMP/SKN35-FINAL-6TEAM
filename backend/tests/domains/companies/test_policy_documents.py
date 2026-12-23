"""Fictional customer-facing policy files and a recording MySQL connection."""

from unittest.mock import MagicMock

import pytest

from app.companies import policy_documents as policies


@pytest.fixture
def registry(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.lastrowid = 18
    monkeypatch.setattr(policies, "get_connection", lambda: connection)
    return connection, cursor


def fixture_policy(**overrides):
    fields = dict(
        topic="shipping_fee",
        version=1,
        title="시험 판매사 배송비",
        text="시험용 정책입니다. 기본 배송비는 5,000원입니다.",
        source_url="https://example.com/fictional/shipping",
    )
    return policies.PolicyDocument(**(fields | overrides))


def test_register_publish_and_version_rules(registry, tmp_path):
    connection, cursor = registry
    name = "시험 판매사"
    doc = fixture_policy()
    cursor.fetchone.side_effect = [(name,), None]
    assert policies.publish_policy("interior", 32, name, doc, root=tmp_path) == 18
    writes = [call.args for call in cursor.execute.call_args_list]
    assert writes[0][1] == (32, "interior", name)
    assert "FOR UPDATE" in writes[1][0]
    assert writes[1][1] == (32, "interior")
    assert "buildwise_interior.documents" in writes[2][0]
    file_ref = writes[-1][1][1]
    assert policies.PolicyDocument.model_validate_json((tmp_path / file_ref).read_bytes()) == doc
    # Restoring the identical publication also repairs an interrupted volume restore.
    (tmp_path / file_ref).unlink()

    for version, amount_changed in ((1, False), (1, True), (2, True)):
        cursor.execute.reset_mock()
        cursor.fetchone.side_effect = [(name,), (18, file_ref)]
        new = fixture_policy(
            version=version, text="시험용 배송비 변경." if amount_changed else doc.text
        )
        if version == 1 and amount_changed:
            with pytest.raises(ValueError, match="버전"):
                policies.publish_policy("interior", 32, name, new, root=tmp_path)
            connection.rollback.assert_called_once()
        else:
            assert policies.publish_policy("interior", 32, name, new, root=tmp_path) == 18
            assert (tmp_path / file_ref).is_file()
        if version == 1:
            assert not any(
                "INSERT INTO buildwise_interior.documents" in c.args[0]
                for c in cursor.execute.call_args_list
            )
        else:
            new_ref = cursor.execute.call_args.args[1][1]
            assert new_ref != file_ref
            cursor.fetchone.side_effect = [(name,), (19, new_ref)]
            with pytest.raises(ValueError, match="버전"):
                policies.publish_policy("interior", 32, name, doc, root=tmp_path)
    cursor.fetchone.side_effect = [("다른 판매사",)]
    with pytest.raises(ValueError, match="기업"):
        policies.publish_policy("interior", 32, name, doc, root=tmp_path)


def test_read_scope_and_integrity(registry, tmp_path):
    _, cursor = registry
    name = "시험 판매사"
    doc = fixture_policy()
    cursor.fetchone.side_effect = [(name,), None]
    policies.publish_policy("hardware", 41, name, doc, root=tmp_path)
    file_ref = cursor.execute.call_args.args[1][1]
    cursor.fetchone.side_effect = [(18, file_ref)]
    assert policies.load_policy("hardware", 41, doc.topic, root=tmp_path) == doc
    sql, args = cursor.execute.call_args.args
    assert "dev_database.documents" in sql and "d.company_id=%s" in sql
    assert "c.domain_id AS BINARY" in sql and "d.kind AS BINARY" in sql
    assert "d.index_status='indexed'" in sql
    assert args == (41, "hardware", "policy_shipping_fee")

    for domain, company_id, topic in (
        ("hardware", 42, doc.topic),
        ("interior", 41, doc.topic),
        ("hardware", 41, "delivery_time"),
    ):
        cursor.fetchone.side_effect = [(18, file_ref)]
        with pytest.raises(ValueError, match="범위"):
            policies.load_policy(domain, company_id, topic, root=tmp_path)
    cursor.fetchone.side_effect = [None]
    assert policies.load_policy("hardware", 42, doc.topic, root=tmp_path) is None
    (tmp_path / file_ref).write_text("손상된 시험 파일", encoding="utf-8")
    cursor.fetchone.side_effect = [(18, file_ref)]
    with pytest.raises(ValueError, match="본문"):
        policies.load_policy("hardware", 41, doc.topic, root=tmp_path)


def test_local_document_can_be_published_and_loaded_without_a_url(registry, tmp_path):
    _, cursor = registry
    fields = fixture_policy().model_dump(exclude={"source_url"})
    doc = policies.PolicyDocument.model_validate(fields)
    assert doc.source_url == ""
    cursor.fetchone.side_effect = [("시험 판매사",), None]
    assert policies.publish_policy("interior", 27, "시험 판매사", doc, root=tmp_path) == 18
    file_ref = cursor.execute.call_args.args[1][1]
    cursor.fetchone.side_effect = [(18, file_ref)]
    assert policies.load_policy("interior", 27, doc.topic, root=tmp_path) == doc


def test_rolled_back_publish_leaves_no_readable_row_and_identical_retry_works(registry, tmp_path):
    connection, cursor = registry
    doc = fixture_policy()
    name = "가상 판매사"
    cursor.fetchone.side_effect = [(name,), None]
    connection.commit.side_effect = OSError("simulated database failure")
    with pytest.raises(OSError, match="database"):
        policies.publish_policy("hardware", 83, name, doc, root=tmp_path)
    connection.rollback.assert_called_once()
    assert len(list(tmp_path.rglob("*.json"))) == 1
    cursor.fetchone.side_effect = [None]
    assert policies.load_policy("hardware", 83, doc.topic, root=tmp_path) is None
    connection.commit.side_effect = None
    cursor.fetchone.side_effect = [(name,), None]
    assert policies.publish_policy("hardware", 83, name, doc, root=tmp_path) == 18
    assert len(list(tmp_path.rglob("*.json"))) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"topic": "internal"},
        {"version": True},
        {"version": 0},
        {"text": " "},
        {"source_url": "file:///tmp/test"},
        {"source_url": "https://127.0.0.1/d"},
        {"source_url": "https://user@example.com/d"},
        {"source_url": "http://example.com/d"},
        {"company_id": 42},
    ],
)
def test_only_valid_published_policy_is_accepted(overrides):
    with pytest.raises(ValueError):
        fixture_policy(**overrides)
