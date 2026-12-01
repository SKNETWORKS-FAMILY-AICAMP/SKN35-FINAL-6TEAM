"""Operator command to change an existing storefront administrator's credentials."""

import argparse
import sys
import warnings
from contextlib import closing
from getpass import GetPassWarning, getpass

from mysql.connector import Error, errorcode

from app.api.pc_admin_auth import MAX_LOGIN_ID_LENGTH, hash_password, valid_login_id
from app.db.connection import get_connection
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID

_TARGETS = {
    "pc": ("dev_database", SHOP_COMPANY_ID, "hardware"),
    "interior": ("buildwise_interior", INTERIOR_COMPANY_ID, "interior"),
}


def change_credentials(
    domain: str, login_id: str, password: str, *, new_login_id: str | None = None
) -> None:
    """Update only the selected company administrator and preserve its account ID."""
    if domain not in _TARGETS:
        raise ValueError("관리 도메인은 pc 또는 interior여야 합니다.")
    destination = login_id if new_login_id is None else new_login_id
    if not valid_login_id(login_id) or not valid_login_id(destination):
        raise ValueError(f"아이디는 양끝 공백 없이 1~{MAX_LOGIN_ID_LENGTH}자로 입력해 주세요.")
    password_hash = hash_password(password)
    schema, company_id, domain_id = _TARGETS[domain]

    with closing(get_connection()) as connection, connection.cursor() as cursor:
        connection.start_transaction()
        try:
            cursor.execute(
                f"SELECT a.account_id FROM {schema}.accounts a "
                f"JOIN {schema}.companies c ON c.company_id=a.company_id "
                "WHERE a.company_id=%s AND a.login_id=%s AND CAST(a.role AS BINARY)='admin' "
                "AND CAST(c.domain_id AS BINARY)=%s FOR UPDATE",
                (company_id, login_id, domain_id),
            )
            account = cursor.fetchone()
            if account is None:
                raise ValueError("이 기업에서 해당 관리자 계정을 찾을 수 없습니다.")
            cursor.execute(
                f"UPDATE {schema}.accounts SET login_id=%s,password_hash=%s "
                "WHERE company_id=%s AND account_id=%s AND CAST(role AS BINARY)='admin'",
                (destination, password_hash, company_id, account[0]),
            )
            if cursor.rowcount != 1:
                raise ValueError("변경할 관리자 계정을 확인하지 못했습니다.")
            connection.commit()
        except Error, ValueError, KeyboardInterrupt:
            connection.rollback()
            raise


def main() -> int:
    parser = argparse.ArgumentParser(description="기존 관리자 계정 로그인 정보 변경")
    parser.add_argument(
        "--domain", required=True, choices=_TARGETS, help="관리자 계정의 기업 도메인"
    )
    parser.add_argument("--login-id", required=True, help="현재 관리자 로그인 아이디")
    parser.add_argument("--new-login-id", help="변경할 로그인 아이디")
    args = parser.parse_args()

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("새 관리자 비밀번호: ")
            confirmation = getpass("새 관리자 비밀번호 확인: ")
    except GetPassWarning, EOFError, KeyboardInterrupt:
        print("비밀번호를 숨겨 입력할 수 있는 터미널에서 실행해 주세요.", file=sys.stderr)
        return 1

    try:
        if password != confirmation:
            raise ValueError("입력한 비밀번호가 서로 다릅니다.")
        change_credentials(args.domain, args.login_id, password, new_login_id=args.new_login_id)
    except UnicodeError:
        print("비밀번호에 저장할 수 없는 문자가 있습니다.", file=sys.stderr)
        return 1
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except (Error, OSError, KeyboardInterrupt) as error:
        if isinstance(error, Error) and error.errno == errorcode.ER_DUP_ENTRY:
            message = "이 기업에 변경할 아이디가 이미 등록되어 있습니다."
        else:
            message = (
                "관리자 로그인 정보 변경을 확인하지 못했습니다. DB 연결과 권한을 확인해 주세요."
            )
        print(message, file=sys.stderr)
        return 1

    print("관리자 로그인 정보를 변경했습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
