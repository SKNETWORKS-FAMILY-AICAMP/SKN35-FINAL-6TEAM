"""실행기 공통 정의: 오류 종류, 도메인 사건, 시각·입력 도우미. 다른 모듈은 여기서 가져온다."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

KST = timezone(timedelta(hours=9))
ROLES = {"center", "consult", "sales", "stock", "docs"}
ALLOWED_DOMAINS = {"pc", "interior"}


class RuntimeErrorCode(ValueError):
    """입력·업무 규칙 오류. 호출부가 사용자에게 안전한 문구로 바꿀 수 있다."""


@dataclass(frozen=True)
class DomainEvent:
    event_id: str
    storefront: str
    company_id: int
    kind: str
    occurred_at: str
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.event_id or len(self.event_id) > 160:
            raise RuntimeErrorCode("event_id가 필요합니다.")
        if (
            self.storefront not in ALLOWED_DOMAINS
            or isinstance(self.company_id, bool)
            or not isinstance(self.company_id, int)
            or self.company_id <= 0
        ):
            raise RuntimeErrorCode("도메인 또는 회사 번호가 올바르지 않습니다.")
        if not isinstance(self.payload, dict):
            raise RuntimeErrorCode("payload는 객체여야 합니다.")
        try:
            parsed = datetime.fromisoformat(self.occurred_at)
        except (TypeError, ValueError) as exc:
            raise RuntimeErrorCode("occurred_at이 올바르지 않습니다.") from exc
        if parsed.tzinfo is None:
            raise RuntimeErrorCode("occurred_at에 시간대가 필요합니다.")


def _now() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _utc(value: str) -> str:
    # 팀 MySQL 시각 칸이 VARCHAR(30)이라 초 단위로 자른다(12-10 로그인 500 버그와 같은 함정).
    return datetime.fromisoformat(value).astimezone(UTC).isoformat(timespec="seconds")


def _aware(value: str, name: str = "시각") -> datetime:
    """시간대가 있는 ISO 시각만 받는다. 없으면 서버 시간대로 추측하지 않고 거부한다."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeErrorCode(f"{name}이 올바르지 않습니다.") from exc
    if parsed.tzinfo is None:
        raise RuntimeErrorCode(f"{name}에 시간대가 필요합니다.")
    return parsed


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _required_text(payload: dict, key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise RuntimeErrorCode(f"{key}가 필요합니다.")
    return value.strip()


def _positive_int(payload: dict, key: str) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise RuntimeErrorCode(f"{key}는 양의 정수여야 합니다.")
    return value
