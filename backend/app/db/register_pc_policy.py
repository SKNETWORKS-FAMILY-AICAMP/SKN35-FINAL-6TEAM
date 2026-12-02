"""Validate and register a seller-approved v1 policy for one PC company."""

import argparse
import json
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from mysql.connector import Error

from app.db.connection import get_connection
from app.db.reference_quotes import PolicyFees, policy_datetime


def register_v1(connection, company_id: int, effective_at: datetime, fees: PolicyFees) -> int:
    """Insert v1 or return its ID when the exact same approved terms are retried."""
    if type(company_id) is not int or company_id <= 0:
        raise ValueError("기업 번호는 양의 정수여야 합니다.")
    effective_utc = policy_datetime(effective_at).replace(tzinfo=None)
    connection.start_transaction()
    try:
        with connection.cursor(dictionary=True) as cursor:
            cursor.execute(
                "SELECT company_id FROM companies"
                " WHERE company_id=%s AND CAST(domain_id AS BINARY)='hardware' FOR UPDATE",
                (company_id,),
            )
            if not cursor.fetchone():
                raise ValueError("등록된 PC 기업을 확인해 주세요.")
            cursor.execute(
                "SELECT policy_id, fees, effective_at FROM policies"
                " WHERE company_id=%s AND version=1 FOR UPDATE",
                (company_id,),
            )
            if existing := cursor.fetchone():
                stored = existing["fees"]
                if isinstance(stored, str | bytes):
                    stored = json.loads(stored)
                if (
                    existing["effective_at"] != effective_utc
                    or PolicyFees.model_validate(stored) != fees
                ):
                    raise ValueError("다른 내용의 v1 정책이 이미 등록되어 있습니다.")
                policy_id = existing["policy_id"]
            else:
                cursor.execute(
                    "INSERT INTO policies (company_id, version, fees, effective_at) VALUES (%s,1,%s,%s)",
                    (company_id, fees.model_dump_json(), effective_utc),
                )
                policy_id = cursor.lastrowid
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    return policy_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="승인된 PC 기업 판매 정책 v1 등록")
    parser.add_argument("--company-id", required=True, type=int, help="기존 PC 기업 번호")
    parser.add_argument("--effective-at", required=True, help="시간대를 포함한 ISO 8601 적용 시각")
    parser.add_argument(
        "--fees-file",
        required=True,
        type=Path,
        help="shipping_fee, free_shipping_over, assembly_fee, discount_rate가 명시된 JSON",
    )
    parser.add_argument("--apply", action="store_true", help="지정한 DB에 v1 정책을 등록합니다.")
    args = parser.parse_args(argv)
    try:
        if args.company_id <= 0:
            raise ValueError("기업 번호는 양의 정수여야 합니다.")
        effective_at = policy_datetime(args.effective_at)
        try:
            fees = PolicyFees.model_validate_json(args.fees_file.read_text(encoding="utf-8"))
        except OSError, ValueError:
            raise ValueError("승인된 요금 JSON 파일과 필수 항목을 확인해 주세요.") from None
        if not args.apply:
            print(
                f"정책 v1 입력 확인 완료. 기업 {args.company_id}, 적용 시각 {effective_at.isoformat()}"
            )
            return 0
        with closing(get_connection()) as connection:
            policy_id = register_v1(connection, args.company_id, effective_at, fees)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except (Error, OSError) as error:
        errno = getattr(error, "errno", None)
        print(
            f"정책을 저장할 수 없습니다. DB 연결과 스키마를 확인해 주세요. (코드 {errno})",
            file=sys.stderr,
        )
        return 1
    print(f"정책 v1 확인 완료. 정책 번호 {policy_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
