"""Store customer-facing seller policy documents in the domain's existing document registry."""

import hashlib
import ipaddress
import json
import os
import re
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.db.connection import get_connection

PolicyTopic = Literal["shipping_fee", "delivery_time", "installation_fee", "installation_service"]
_SCHEMAS = {"hardware": "dev_database", "interior": "buildwise_interior"}
_FILE_NAME = re.compile(r"([1-9][0-9]{0,9})-([0-9a-f]{64})\.json")


class PolicyDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, str_strip_whitespace=True)

    topic: PolicyTopic
    version: int = Field(ge=1, le=2**31 - 1)
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=5000)
    source_url: str = Field(default="", max_length=2048)

    @field_validator("source_url")
    @classmethod
    def public_https_source(cls, value: str) -> str:
        if not value:
            return ""
        url = HttpUrl(value)
        host = (url.host or "").strip("[]").rstrip(".").lower()
        if (
            url.scheme != "https"
            or url.username is not None
            or url.password is not None
            or "\\" in value
            or any(char.isspace() or not char.isprintable() for char in value)
        ):
            raise ValueError("고객에게 공개할 HTTPS 문서 주소를 입력해 주세요.")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host or host.endswith((".localhost", ".local", ".internal")):
                raise ValueError("공개 호스트의 문서 주소를 입력해 주세요.") from None
        else:
            if not address.is_global or address.is_multicast:
                raise ValueError("공개 호스트의 문서 주소를 입력해 주세요.")
        return str(url)


def _schema(domain: str, company_id: int, topic: str) -> str:
    if domain not in _SCHEMAS or topic not in get_args(PolicyTopic):
        raise ValueError("지원하는 도메인과 정책 항목을 선택해 주세요.")
    if type(company_id) is not int or not 1 <= company_id < 2**64:
        raise ValueError("기업 번호는 유효한 양의 정수여야 합니다.")
    return _SCHEMAS[domain]


def _latest(cursor, schema, domain, company_id, topic):
    cursor.execute(
        f"SELECT d.document_id, d.file_ref FROM {schema}.documents d "
        f"JOIN {schema}.companies c ON c.company_id=d.company_id "
        "WHERE d.company_id=%s AND CAST(c.domain_id AS BINARY)=%s "
        "AND CAST(d.kind AS BINARY)=%s AND d.index_status='indexed' "
        "ORDER BY d.document_id DESC LIMIT 1",
        (company_id, domain, f"policy_{topic}"),
    )
    return cursor.fetchone()


def _read(root: Path, prefix: Path, ref: str, topic: str) -> PolicyDocument:
    relative = Path(ref)
    match = _FILE_NAME.fullmatch(relative.name)
    if relative.parent != prefix or not match:
        raise ValueError("등록된 정책 문서 참조가 해당 기업 범위와 일치하지 않습니다.")
    path = _scoped_path(root, relative)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != match[2]:
        raise ValueError("등록된 정책 문서의 본문이 변경되었습니다.")
    doc = PolicyDocument.model_validate_json(data)
    if doc.topic != topic or doc.version != int(match[1]):
        raise ValueError("등록된 정책 문서의 항목이나 버전이 일치하지 않습니다.")
    return doc


def _scoped_path(root: Path, relative: Path) -> Path:
    path = root.resolve() / relative
    if path.resolve() != path:
        raise ValueError("정책 문서 경로에 사용할 수 없는 연결이 있습니다.")
    return path


def _store(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as pending:
        pending.write(data)
        pending.flush()
        os.fsync(pending.fileno())
        pending.close()
        try:
            os.link(pending.name, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError("같은 파일 참조에 서로 다른 정책 내용이 있습니다.") from None


def publish_policy(
    domain: str, company_id: int, company_name: str, document: PolicyDocument, *, root: Path
) -> int:
    """Register the seller and publish an immutable document; replay returns its existing ID."""
    schema = _schema(domain, company_id, document.topic)
    if (
        not 1 <= len(company_name) <= 100
        or company_name.strip() != company_name
        or not company_name.isprintable()
    ):
        raise ValueError("기업 이름은 양끝 공백 없이 1~100자로 입력해 주세요.")
    data = json.dumps(
        document.model_dump(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    prefix = Path(domain, str(company_id), document.topic)
    ref = prefix / f"{document.version}-{hashlib.sha256(data).hexdigest()}.json"
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        connection.start_transaction()
        try:
            # This company row serializes concurrent publishes, including first-time registration.
            cursor.execute(
                f"INSERT INTO {schema}.companies (company_id,domain_id,name) VALUES (%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE company_id=company_id",
                (company_id, domain, company_name),
            )
            cursor.execute(
                f"SELECT name FROM {schema}.companies "
                "WHERE company_id=%s AND CAST(domain_id AS BINARY)=%s FOR UPDATE",
                (company_id, domain),
            )
            if cursor.fetchone() != (company_name,):
                raise ValueError("등록된 기업의 이름 또는 도메인이 일치하지 않습니다.")
            previous = _latest(cursor, schema, domain, company_id, document.topic)
            if previous:
                if previous[1] == ref.as_posix():
                    # Restore a missing blob on an exact replay without changing its identity.
                    _store(_scoped_path(root, ref), data)
                    connection.commit()
                    return previous[0]
                current = _read(root, prefix, previous[1], document.topic)
                if document.version <= current.version:
                    raise ValueError(
                        "이미 발행한 버전은 변경할 수 없습니다. 더 높은 버전을 입력해 주세요."
                    )
            # A failed database commit can leave an unlisted file. A retry safely reuses it.
            _store(_scoped_path(root, ref), data)
            cursor.execute(
                f"INSERT INTO {schema}.documents (company_id,file_ref,kind,index_status) "
                "VALUES (%s,%s,%s,'indexed')",
                (company_id, ref.as_posix(), f"policy_{document.topic}"),
            )
            document_id = cursor.lastrowid
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
    return document_id


def load_policy(domain: str, company_id: int, topic: str, *, root: Path) -> PolicyDocument | None:
    """Read the most recently published document for the exact seller and topic."""
    schema = _schema(domain, company_id, topic)
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        row = _latest(cursor, schema, domain, company_id, topic)
    if row is None:
        return None
    return _read(root, Path(domain, str(company_id), topic), row[1], topic)
