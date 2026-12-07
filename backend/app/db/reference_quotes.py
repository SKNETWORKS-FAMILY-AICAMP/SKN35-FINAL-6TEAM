"""Company-scoped sale policy and immutable snapshots for PC reference quotes."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_MAX_KRW = 9_999_999_999_999
StoreResult = Literal[
    "saved", "no_policy", "policy_requires_contract", "invalid_policy", "draft_not_saved"
]


class PolicyFees(BaseModel):
    """Approved quote-level KRW terms, including explicit zero or no threshold."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    shipping_fee: int = Field(strict=True, ge=0, le=_MAX_KRW)
    free_shipping_over: int | None = Field(strict=True, ge=0, le=_MAX_KRW)
    assembly_fee: int = Field(strict=True, ge=0, le=_MAX_KRW)
    discount_rate: Decimal = Field(ge=0, le=Decimal("0.5"))

    @field_validator("discount_rate", mode="before")
    @classmethod
    def discount_is_numeric(cls, value):
        if isinstance(value, bool):
            raise ValueError("할인율은 숫자여야 합니다.")
        return value


@dataclass(frozen=True)
class Policy:
    policy_id: int
    company_id: int
    version: int
    effective_at: datetime
    fees: PolicyFees

    def snapshot(self) -> dict:
        return {
            "policy_id": self.policy_id,
            "version": self.version,
            "effective_at": self.effective_at.isoformat(),
            "fees": self.fees.model_dump(mode="json"),
        }


@dataclass(frozen=True)
class QuotePrice:
    policy: Policy
    subtotal: int
    shipping_fee: int
    assembly_fee: int
    discount: int

    @property
    def total_amount(self) -> int:
        return self.subtotal + self.shipping_fee + self.assembly_fee - self.discount

    def fee_breakdown(self) -> dict[str, int]:
        return {
            "shipping_fee": self.shipping_fee,
            "assembly_fee": self.assembly_fee,
            "discount": self.discount,
        }


class ReferenceQuoteConflict(ValueError):
    """An existing quote ID or version has different immutable data."""


def policy_datetime(value: datetime | str) -> datetime:
    """Normalize a timezone-aware timestamp to the UTC used by the connector."""
    instant = datetime.fromisoformat(value) if isinstance(value, str) else value
    if instant.utcoffset() is None:
        raise ValueError("정책 적용일과 견적 생성 시각에는 시간대가 필요합니다.")
    return instant.astimezone(UTC)


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _json_object(value):
    return json.loads(value) if isinstance(value, str | bytes) else value


def _policy(row, company_id) -> Policy:
    effective_at = row["effective_at"]
    if effective_at.utcoffset() is None:
        effective_at = effective_at.replace(tzinfo=UTC)
    return Policy(
        policy_id=row["policy_id"],
        company_id=company_id,
        version=row["version"],
        effective_at=effective_at,
        fees=PolicyFees.model_validate(_json_object(row["fees"])),
    )


def effective_policy(
    cursor, company_id: int, created_at: datetime | str, *, interior: bool = False
) -> Policy | None:
    """Read the latest approved policy that was effective when a draft was created."""
    table = "buildwise_interior.policies" if interior else "policies"
    cursor.execute(
        f"SELECT policy_id, version, fees, effective_at FROM {table}"
        " WHERE company_id=%s AND effective_at<=%s"
        " ORDER BY effective_at DESC, version DESC LIMIT 1",
        (company_id, policy_datetime(created_at).replace(tzinfo=None)),
    )
    row = cursor.fetchone()
    return _policy(row, company_id) if row else None


def price_quote(policy: Policy, subtotal: int) -> QuotePrice:
    """Apply existing subtotal-based shipping and discount rounding semantics."""
    if type(subtotal) is not int or not 0 <= subtotal <= _MAX_KRW:
        raise ValueError("견적 상품 합계가 저장할 수 있는 원화 범위를 벗어났습니다.")
    fees = policy.fees
    threshold = fees.free_shipping_over
    price = QuotePrice(
        policy,
        subtotal,
        0 if threshold is not None and subtotal >= threshold else fees.shipping_fee,
        fees.assembly_fee,
        round(Decimal(subtotal) * fees.discount_rate),
    )
    if price.total_amount > _MAX_KRW:
        raise ValueError("정책 적용 견적 합계가 저장할 수 있는 원화 범위를 벗어났습니다.")
    return price


def _items(draft: dict) -> list[tuple[str, str, int, int]]:
    items = []
    for item in draft["items"]:
        source = item["source_key"]
        name = item["part_name_snapshot"]
        quantity = item["quantity"]
        unit_price = item["unit_price"]
        if (
            not isinstance(source, str)
            or not source.strip()
            or len(source) > 255
            or not isinstance(name, str)
            or not 1 <= len(name) <= 255
            or type(quantity) is not int
            or not 1 <= quantity <= 0xFFFFFFFF
            or type(unit_price) is not int
            or not 0 <= unit_price <= _MAX_KRW
        ):
            raise ValueError("품목의 상품 키, 이름, 수량 또는 가격을 확인해 주세요.")
        items.append((source, name, quantity, unit_price))
    if not items:
        raise ValueError("저장할 견적 품목이 없습니다.")
    return items


def _check_saved_quote(cursor, company_id, quote_id, expected, items, existing, status, pricing):
    saved = (
        existing["session_id"],
        existing["requirement_version"],
        existing["quote_version"],
        existing["currency"],
        existing["subtotal"],
        existing["total_amount"],
        existing["created_at"],
    )
    if saved != expected or (
        pricing is not None
        and (
            existing["policy_id"] != pricing.policy.policy_id
            or _json_object(existing["policy_snapshot"]) != pricing.policy.snapshot()
            or _json_object(existing["fee_breakdown"]) != pricing.fee_breakdown()
        )
    ):
        raise ReferenceQuoteConflict("이미 저장한 견적의 금액, 범위 또는 적용 정책이 다릅니다.")
    cursor.execute(
        "SELECT source_ref, name_snapshot, quantity, unit_price FROM reference_quote_items"
        " WHERE company_id=%s AND quote_id=%s ORDER BY quote_item_id",
        (company_id, quote_id),
    )
    saved_items = [
        (row["source_ref"], row["name_snapshot"], row["quantity"], row["unit_price"])
        for row in cursor.fetchall()
    ]
    if saved_items != items:
        raise ReferenceQuoteConflict("이미 저장한 견적과 품목이 다릅니다.")
    if status == "CONFIRMED" and existing["status"] == "DRAFT":
        cursor.execute(
            "UPDATE reference_quotes SET status='CONFIRMED'"
            " WHERE company_id=%s AND quote_id=%s AND status='DRAFT'",
            (company_id, quote_id),
        )


def store_reference_quote(
    cursor,
    company_id: int,
    session_id: str,
    requirement_version: int,
    draft: dict,
    *,
    pricing: QuotePrice | None = None,
) -> StoreResult:
    """Store quote and items in the recorder's existing transaction.

    An applied price can be passed by a quote producer that displays its policy
    charges. The current PC contract only displays the item subtotal, so this
    path persists that quote only if effective policy adjustments are all zero.
    """
    quote_id = draft["quote_id"]
    version = draft["version"]
    status = draft["status"]
    total = draft["total_amount"]
    if (
        draft["consultation_id"] != session_id
        or type(requirement_version) is not int
        or not 1 <= requirement_version <= 0xFFFFFFFF
        or type(version) is not int
        or not 1 <= version <= 0xFFFFFFFF
        or status not in {"DRAFT", "CONFIRMED"}
        or draft["currency"] != "KRW"
        or type(total) is not int
        or not 0 <= total <= _MAX_KRW
    ):
        raise ValueError("견적 저장에 필요한 상담, 버전, 통화 또는 금액이 유효하지 않습니다.")
    items = _items(draft)
    subtotal = sum(quantity * price for _, _, quantity, price in items)
    created_at = policy_datetime(draft["created_at"]).replace(tzinfo=None)

    # Serialize any competing inserts for this session before checking the ID
    # and version. The unique keys protect both identities in the database.
    cursor.execute(
        "SELECT session_id FROM consultation_sessions"
        " WHERE company_id=%s AND session_id=%s FOR UPDATE",
        (company_id, session_id),
    )
    if not cursor.fetchone():
        raise ReferenceQuoteConflict("같은 회사의 상담이 존재해야 견적을 저장할 수 있습니다.")
    cursor.execute(
        "SELECT session_id, requirement_version, quote_version, currency, subtotal,"
        " total_amount, created_at, status, policy_id, policy_snapshot, fee_breakdown"
        " FROM reference_quotes WHERE company_id=%s AND quote_id=%s FOR UPDATE",
        (company_id, quote_id),
    )
    if existing := cursor.fetchone():
        expected = (session_id, requirement_version, version, "KRW", subtotal, total, created_at)
        _check_saved_quote(cursor, company_id, quote_id, expected, items, existing, status, pricing)
        return "saved"
    if status == "CONFIRMED":
        # A policy registered after a draft must not be attached to that quote on confirmation.
        return "draft_not_saved"

    try:
        if pricing is None:
            policy = effective_policy(cursor, company_id, draft["created_at"])
            if policy is None:
                return "no_policy"
            pricing = price_quote(policy, subtotal)
            if any(pricing.fee_breakdown().values()):
                return "policy_requires_contract"
        else:
            cursor.execute(
                "SELECT policy_id, version, fees, effective_at FROM policies"
                " WHERE company_id=%s AND policy_id=%s AND effective_at<=%s",
                (company_id, pricing.policy.policy_id, created_at),
            )
            row = cursor.fetchone()
            if row is None or pricing != price_quote(_policy(row, company_id), subtotal):
                raise ReferenceQuoteConflict(
                    "견적에 적용된 정책과 요금을 회사 정책에서 확인할 수 없습니다."
                )
    except ReferenceQuoteConflict:
        raise
    except ValueError:
        return "invalid_policy"
    if total != pricing.total_amount:
        raise ReferenceQuoteConflict(
            "품목과 적용 정책의 견적 합계가 화면에 표시된 금액과 다릅니다."
        )

    cursor.execute(
        "SELECT quote_id FROM reference_quotes WHERE company_id=%s AND session_id=%s"
        " AND requirement_version=%s AND quote_version=%s FOR UPDATE",
        (company_id, session_id, requirement_version, version),
    )
    if cursor.fetchone():
        raise ReferenceQuoteConflict("같은 상담과 설문 버전에 동일한 견적 버전이 이미 있습니다.")
    cursor.execute(
        "INSERT INTO reference_quotes (company_id, session_id, requirement_version, quote_id,"
        " quote_version, policy_id, status, currency, subtotal, total_amount, fee_breakdown,"
        " policy_snapshot, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,'KRW',%s,%s,%s,%s,%s)",
        (
            company_id,
            session_id,
            requirement_version,
            quote_id,
            version,
            pricing.policy.policy_id,
            status,
            subtotal,
            total,
            _json(pricing.fee_breakdown()),
            _json(pricing.policy.snapshot()),
            created_at,
        ),
    )
    cursor.executemany(
        "INSERT INTO reference_quote_items (company_id, quote_id, source_ref, name_snapshot,"
        " quantity, unit_price) VALUES (%s,%s,%s,%s,%s,%s)",
        [(company_id, quote_id, *item) for item in items],
    )
    return "saved"
