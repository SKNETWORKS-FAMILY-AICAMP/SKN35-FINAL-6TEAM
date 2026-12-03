"""Publish a seller-approved policy or ask a question in one seller's scope."""

import argparse
import sys
from pathlib import Path

from mysql.connector import Error as MySQLError
from pydantic import ValidationError

from app.companies.policy_consultation import answer_policy, format_policy_source, policy_root
from app.companies.policy_documents import PolicyDocument, publish_policy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="기업별 고객 공개 정책 문서 등록·상담 (운영자용)")
    commands = parser.add_subparsers(dest="command", required=True)
    publish = commands.add_parser(
        "publish", help="기업을 확인하거나 등록하고 고객 공개 정책을 게시합니다."
    )
    publish.add_argument("--company-name", required=True)
    publish.add_argument("--file", type=Path, required=True, help="판매처가 승인한 정책 JSON")
    consult = commands.add_parser("consult", help="지정한 기업의 고객 공개 정책으로 답변합니다.")
    consult.add_argument("-q", "--question", required=True)
    for command in (publish, consult):
        command.add_argument("--domain", choices=("hardware", "interior"), required=True)
        command.add_argument("--company-id", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        if not 0 < args.company_id <= 2**64 - 1:
            raise ValueError("기업 번호는 유효한 양의 정수여야 합니다.")
        if args.command == "publish":
            document = PolicyDocument.model_validate_json(args.file.read_bytes())
            doc_id = publish_policy(
                args.domain, args.company_id, args.company_name, document, root=policy_root()
            )
            print(
                f"{args.domain} 기업 {args.company_id} · {document.title} v{document.version} 게시 확인 (문서 {doc_id})"
            )
        else:
            if not 1 <= len(args.question.strip()) <= 2000:
                raise ValueError("질문은 1~2,000자로 입력해 주세요.")
            reply = answer_policy(args.question, domain=args.domain, company_id=args.company_id)
            if reply is None:
                print("배송비·배송 소요 기간·설치비·설치 서비스에 관한 질문을 입력해 주세요.")
                return 0
            print(reply["text"])
            for n, source in enumerate(reply["sources"], start=1):
                print(format_policy_source(n, source))
    except ValidationError as error:
        for issue in error.errors(include_url=False, include_input=False):
            print(
                f"정책 문서 형식 오류 {'.'.join(map(str, issue['loc']))} {issue['msg']}",
                file=sys.stderr,
            )
        return 1
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except OSError, MySQLError:
        print(
            "정책 문서를 처리할 수 없습니다. 입력 파일, 문서 저장소와 DB 연결을 확인해 주세요.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
