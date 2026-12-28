"""판매자에게 읽기 전용으로 설명하는 5역할 봇. 사업 결정을 실행하지 않는다."""

from __future__ import annotations

import weakref
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .engine import AgentRuntime, RuntimeErrorCode
from .retrieval import ReviewedRetriever, evidence_draft

# from_staff가 만든 객체만 기억한다(객체 자체 기준). dataclasses.replace나 직접 생성으로 만든
# 복사본은 여기에 없으므로 check()에서 거부된다. 실수 방지 장치이며, 진짜 경계는 팀 서버의
# 로그인 의존성(current_staff)이다.
_ISSUED: weakref.WeakValueDictionary[int, SellerScope] = weakref.WeakValueDictionary()


@dataclass(frozen=True)
class SellerScope:
    """인증된 판매자(어드민 직원)의 범위. 직접 만들지 말고 ``from_staff``로만 만든다.

    dev 병합 때 ``staff``는 팀 ``security.current_staff`` 의존성 결과, ``storefront``와
    ``company_id``는 ``store.current_storefront()``·``store.current_company_id()``다.
    요청 본문이나 쿼리 값으로 만들면 안 된다.
    """

    storefront: str
    company_id: int
    seller_ref: str
    role: str

    def __post_init__(self) -> None:
        if (
            self.storefront not in {"pc", "interior"}
            or isinstance(self.company_id, bool)
            or not isinstance(self.company_id, int)
            or self.company_id <= 0
            or not self.seller_ref
        ):
            raise RuntimeErrorCode("인증된 판매자 범위가 필요합니다.")

    @classmethod
    def from_staff(
        cls, staff: Mapping[str, Any], *, storefront: str, company_id: int
    ) -> SellerScope:
        user_id = staff.get("user_id")
        if (
            staff.get("status") != "ACTIVE"
            or isinstance(user_id, bool)
            or not isinstance(user_id, int)
            or user_id <= 0
        ):
            raise RuntimeErrorCode("로그인한 활성 사용자 정보가 필요합니다.")
        scope = cls(storefront, company_id, f"staff:{user_id}", str(staff.get("role", "")))
        _ISSUED[id(scope)] = scope
        return scope

    @property
    def can_approve(self) -> bool:
        return self.role == "ADMIN"

    def check(self) -> None:
        if _ISSUED.get(id(self)) is not self:
            raise RuntimeErrorCode("판매자 범위는 인증된 서버 경로에서만 만들 수 있습니다.")


def _admin(scope: SellerScope) -> None:
    scope.check()
    if not scope.can_approve:
        raise RuntimeErrorCode("이 계정으로는 할 수 없습니다.")


def decide_as(
    runtime: AgentRuntime,
    scope: SellerScope,
    approval_id: int,
    *,
    approve: bool,
    duration_minutes: int | None = None,
) -> dict[str, Any]:
    """승인·반려는 관리자 역할만. 승인자 이름은 인증 정보에서만 가져온다."""
    _admin(scope)
    return runtime.decide(
        scope.storefront,
        scope.company_id,
        approval_id,
        approve=approve,
        seller_ref=scope.seller_ref,
        duration_minutes=duration_minutes,
    )


def revert_as(runtime: AgentRuntime, scope: SellerScope, customer_ref: str) -> bool:
    """이용 정지 해제도 관리자만. 해제한 사람은 로그인 정보로 이력에 남는다."""
    _admin(scope)
    return runtime.revert_sanction(
        scope.storefront, scope.company_id, customer_ref, seller_ref=scope.seller_ref
    )


class SellerBots:
    """기존 런타임 집계·근거 검색을 한 인터페이스로 제공한다."""

    def __init__(self, runtime: AgentRuntime, retriever: ReviewedRetriever):
        self.runtime = runtime
        self.retriever = retriever

    def ask(self, scope: SellerScope, role: str, intent: str, **arguments: Any) -> dict[str, Any]:
        scope.check()
        domain, company = scope.storefront, scope.company_id
        if role == "center" and intent == "briefing":
            return {
                "role": role,
                "status": "READ_ONLY",
                "data": self.runtime.briefing(domain, company),
            }
        if role == "consult" and intent == "customer_status":
            ref = self._required(arguments, "customer_ref")
            return {
                "role": role,
                "status": "READ_ONLY",
                "data": self.runtime.restriction(domain, company, ref),
            }
        if role == "sales" and intent == "purchase_requests":
            start, end = (self._required(arguments, key) for key in ("from_at", "to_at"))
            return {
                "role": role,
                "status": "READ_ONLY",
                "data": self.runtime.sales_stats(domain, company, from_at=start, to_at=end),
            }
        if role == "stock" and intent == "on_hand":
            ref = self._required(arguments, "product_ref")
            return {
                "role": role,
                "status": "READ_ONLY",
                "data": {
                    "product_ref": ref,
                    "quantity": self.runtime.stock_on_hand(domain, company, ref),
                },
            }
        if role == "docs" and intent == "evidence":
            query = self._required(arguments, "query")
            # 회사 문서: 관리자가 DOCUMENT_REVIEW로 승인한 것만(실행기 검색).
            # 외부 자료(D8 법령 등): 사람 검수 대장에서 세 표시가 모두 확인된 청크만(Retriever).
            company_docs = [
                {
                    "doc_id": hit["doc_id"],
                    "chunk_id": str(hit["chunk_index"]),
                    "source_url": hit["source_url"] or "",
                    "effective_at": hit["effective_at"] or "",
                }
                for hit in self.runtime.search_evidence(domain, company, query)
            ]
            external = self.retriever.search(query, storefront=domain, company_id=company)
            return {
                "role": role,
                "status": "READ_ONLY",
                "data": evidence_draft([*company_docs, *external]),
            }
        raise RuntimeErrorCode("지원하지 않는 역할·질문입니다.")

    @staticmethod
    def _required(arguments: dict[str, Any], key: str) -> str:
        value = arguments.get(key)
        if not isinstance(value, str) or not value.strip():
            raise RuntimeErrorCode(f"{key}가 필요합니다.")
        return value.strip()
