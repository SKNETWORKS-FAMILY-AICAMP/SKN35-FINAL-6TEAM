"""Operator-only command to create an administrator for the active PC shop."""

import argparse
import sys
import warnings
from contextlib import closing
from getpass import GetPassWarning, getpass

from mysql.connector import Error

from app.api.pc_admin_auth import MAX_LOGIN_ID_LENGTH, hash_password, valid_login_id
from app.db.connection import get_connection
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID


def provision_admin(company_name: str, login_id: str, password: str) -> None:
    if (
        not 1 <= len(company_name) <= 100
        or company_name != company_name.strip()
        or not company_name.isprintable()
    ):
        raise ValueError("기업 이름은 1~100자의 표시 가능한 문자로 입력해 주세요.")
    if not valid_login_id(login_id):
        raise ValueError(f"아이디는 양끝 공백 없이 1~{MAX_LOGIN_ID_LENGTH}자로 입력해 주세요.")
    password_hash = hash_password(password)

    with closing(get_connection()) as connection, connection.cursor() as cursor:
        connection.start_transaction()
        try:
            cursor.execute(
                "INSERT INTO companies (company_id,domain_id,name) VALUES (%s,'hardware',%s) "
                "ON DUPLICATE KEY UPDATE company_id=company_id",
                (SHOP_COMPANY_ID, company_name),
            )
            cursor.execute(
                "SELECT domain_id,name FROM companies WHERE company_id=%s",
                (SHOP_COMPANY_ID,),
            )
            if cursor.fetchone() != ("hardware", company_name):
                raise ValueError("이미 등록된 PC 기업의 이름과 일치해야 합니다.")
            cursor.execute(
                "INSERT INTO accounts (company_id,login_id,role,password_hash) "
                "VALUES (%s,%s,'admin',%s)",
                (SHOP_COMPANY_ID, login_id, password_hash),
            )
            connection.commit()
        except Error, ValueError:
            connection.rollback()
            raise


def main() -> int:
    parser = argparse.ArgumentParser(description="PC 재고 관리자 계정 생성")
    parser.add_argument("--company-name", required=True, help="PC 부품을 관리하는 기업 이름")
    parser.add_argument("--login-id", required=True, help="새 관리자의 로그인 아이디")
    args = parser.parse_args()

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("새 관리자 비밀번호: ")
            confirmation = getpass("비밀번호 다시 입력: ")
        if password != confirmation:
            raise ValueError("입력한 비밀번호가 서로 다릅니다.")
        provision_admin(args.company_name.strip(), args.login_id, password)
    except GetPassWarning, EOFError, KeyboardInterrupt:
        print("비밀번호를 숨겨 입력할 수 있는 터미널에서 실행해 주세요.", file=sys.stderr)
        return 1
    except UnicodeError:
        print("비밀번호에 저장할 수 없는 문자가 있습니다.", file=sys.stderr)
        return 1
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except (Error, OSError) as error:
        if isinstance(error, Error) and error.errno == 1062:
            message = "이 기업에 같은 아이디가 이미 등록되어 있습니다."
        else:
            message = "관리자 계정을 저장하지 못했습니다. DB 연결, 012 마이그레이션 및 권한을 확인해 주세요."
        print(message, file=sys.stderr)
        return 1

    print("PC 재고 관리자 계정을 생성했습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
