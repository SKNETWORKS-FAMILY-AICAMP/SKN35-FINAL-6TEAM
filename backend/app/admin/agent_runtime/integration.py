"""팀 어드민 접수 결과를 독립 실행기로 보내는 신뢰 경계.

팀 원본 DB 조회는 병합 시 TrustedSource 구현이 맡는다. HTTP 본문의 상태·근거를
그대로 믿지 않고 인증된 회사/도메인 범위와 원본 사실을 다시 대조한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar, Protocol

from .engine import AgentRuntime, DomainEvent, RuntimeErrorCode


@dataclass(frozen=True)
class SourceFact:
    source_id: str
    storefront: str
    company_id: int
    event_id: str
    occurred_at: str
    kind: str
    status: str
    payload: dict[str, Any]


class TrustedSource(Protocol):
    """팀 DB를 서버 자격으로 읽는 구현. 고객 요청 객체는 전달하지 않는다."""

    def get_fact(
        self, storefront: str, company_id: int, kind: str, source_id: str
    ) -> SourceFact | None: ...


class IntakeBridge:
    """원본 확인 뒤 코드 봇에 전달한다. 팀 DB 쓰기나 승인 실행은 하지 않는다."""

    _kinds: ClassVar[dict[str, tuple[str, str]]] = {
        # 2026-12-14 사용자 정리: 고객 도메인이 "상담 일시정지"(상담 중 욕설 3회 이상)를
        # 확정해 넘긴다. 사건 이름·상태 값은 팀 계약 확인 필요 → 두 이름 모두 받는다.
        "consult_paused": ("PAUSED", "consult.profanity_confirmed"),
        "profanity_confirmed": ("CONFIRMED", "consult.profanity_confirmed"),
        "profanity_corrected": ("CORRECTED", "consult.profanity_corrected"),
        "consult_completed": ("COMPLETED", "consult.completed"),
        "claim_requested": ("REQUESTED", "consult.claim_requested"),
        "purchase_requested": ("REQUESTED", "sale.recorded"),
        # 결제·반품·입고는 받지 않는다. 고객 쪽이 팀 재고를 직접 바꾸므로(2026-12-18)
        # 어드민이 또 더하거나 빼면 두 번 바뀐다. 재고 역할은 팀 재고를 읽기만 한다.
    }

    # 원본 번호(source_id)와 반드시 같아야 하는 payload 칸. 원본이 다른 건을 가리키지 못하게 한다.
    _id_field: ClassVar[dict[str, str]] = {
        "consult_paused": "session_ref",
        "profanity_confirmed": "session_ref",
        "profanity_corrected": "session_ref",
        "consult_completed": "session_ref",
        "claim_requested": "session_ref",
        "purchase_requested": "order_ref",
    }

    def __init__(self, source: TrustedSource, runtime: AgentRuntime):
        self.source = source
        self.runtime = runtime

    def ingest(
        self, *, storefront: str, company_id: int, kind: str, source_id: str
    ) -> dict[str, Any]:
        if storefront not in {"pc", "interior"} or company_id <= 0 or not source_id:
            raise RuntimeErrorCode("인증된 도메인·회사·원본 번호가 필요합니다.")
        if kind not in self._kinds:
            raise RuntimeErrorCode("지원하지 않는 팀 사건입니다.")
        fact = self.source.get_fact(storefront, company_id, kind, source_id)
        if fact is None:
            raise RuntimeErrorCode("팀 원본을 확인하지 못했습니다.")
        expected_status, event_kind = self._kinds[kind]
        if (
            fact.storefront != storefront
            or fact.company_id != company_id
            or fact.source_id != source_id
            or fact.kind != kind
            or fact.status != expected_status
        ):
            raise RuntimeErrorCode("팀 원본의 범위 또는 상태가 맞지 않습니다.")
        payload = dict(fact.payload)
        id_field = self._id_field.get(kind)
        if id_field is not None and payload.setdefault(id_field, source_id) != source_id:
            raise RuntimeErrorCode("팀 원본 번호와 내용의 번호가 다릅니다.")
        if kind == "purchase_requested":
            payload["source_status"] = "PURCHASE_REQUESTED"
        if kind in {"profanity_confirmed", "consult_paused"}:
            if payload.get("termination_reason") != "PROFANITY":
                raise RuntimeErrorCode("욕설로 일시정지된 상담 원본만 집계합니다.")
            payload["decision"] = "confirmed"
            payload["session_status"] = "PAUSED" if kind == "consult_paused" else "COMPLETED"
        return self.runtime.process(
            DomainEvent(
                event_id=fact.event_id,
                storefront=storefront,
                company_id=company_id,
                kind=event_kind,
                occurred_at=fact.occurred_at,
                payload=payload,
            )
        )
