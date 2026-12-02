"""Run domestic bedroom consultation or index its authored cards."""

import argparse
import json
import sys
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path

from app.companies.policy_consultation import answer_policy, format_policy_source
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID

from .catalog_sources import search_catalog_references
from .encoder import open_encoder
from .layout import parse_plan
from .quote_dialogue import QuoteRequest, quote_turn
from .requirements import Requirements, update_requirements
from .retrieval import (
    DEFAULT_CARDS,
    DEFAULT_EXPANDED,
    DEFAULT_INDEX,
    DEFAULT_MODEL_CACHE,
    DEFAULT_SUPPLEMENT,
    index_cards,
    open_retriever,
)
from .service import consult, purchase_topics


def _questions(arguments: list[str] | None) -> Iterator[str]:
    if arguments:
        yield from arguments
        return
    if not sys.stdin.isatty():
        yield from sys.stdin
        return
    while True:
        try:
            question = input("고객> ")
        except EOFError:
            return
        if question.strip() == "/exit":
            return
        yield question


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BUILDWISE 가구 상담 RAG")
    commands = parser.add_subparsers(dest="command", required=True)
    index = commands.add_parser("index", help="가구 카드를 로컬 Qdrant에 적재합니다.")
    index.add_argument("--cards", type=Path, help="기본 카드와 보조 카드 대신 적재할 JSONL")
    index.add_argument(
        "--expanded",
        action="store_true",
        help="확장 가구 상담 카드(consultation_expanded_cards.jsonl)도 함께 적재",
    )
    index.add_argument("--fetch-model", action="store_true", help="캐시에 모델이 없으면 다운로드")
    catalog = commands.add_parser(
        "catalog-search", help="IKEA UK 카탈로그 출처 3,322건에서 SKU·상품명으로 검색합니다."
    )
    catalog.add_argument("query", help="검색어 (SKU, 시리즈명, 가구 유형)")
    catalog.add_argument("--limit", type=int, default=5)
    chat = commands.add_parser(
        "consult",
        help="예산에 맞는 가구 견적과 침대·책상 배치를 상담합니다.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""--layout JSON 형식 (단위 mm)
  room_mm: [방 너비, 깊이]
  bed, desk, chair_space, passage: [x, y, 너비, 깊이]
  keep_clear: 문·창·서랍 열림 직사각형의 목록
  divider: [x, y, 너비, 깊이] 또는 null (생략 가능)

좌표의 원점은 방 안쪽 한 모서리입니다. 전달한 통로와 개폐 영역을
검사합니다. -q를 반복해 상담을 이어가거나, 입력 없이 실행한 후
터미널에서 질문을 제출하세요. /exit로 상담을 종료할 수 있습니다.""",
    )
    chat.add_argument("-q", "--question", action="append", help="상담 질문. 여러 번 지정 가능")
    chat.add_argument("--layout", type=Path, help="검사할 실측 배치 JSON")
    chat.add_argument(
        "--company-id",
        type=int,
        help="가구 가격·재고와 판매 정책을 조회할 기업 번호 (견적 기본값: 가구 시연 기업)",
    )
    for command in (index, chat):
        command.add_argument(
            "--index-path", type=Path, default=DEFAULT_INDEX, help="로컬 Qdrant 경로"
        )
        command.add_argument(
            "--model-cache", type=Path, default=DEFAULT_MODEL_CACHE, help="모델 캐시 경로"
        )
        command.add_argument(
            "--encoder-python", type=Path, help="고정 임베딩 모델을 실행할 ONNX Runtime Python 경로"
        )
    args = parser.parse_args(argv)
    if (
        args.command == "consult"
        and args.company_id is not None
        and not 0 < args.company_id < 2**64
    ):
        chat.error("--company-id에는 유효한 양의 기업 번호를 입력해 주세요.")

    try:
        if args.command == "catalog-search":
            hits = search_catalog_references(args.query, limit=args.limit)
            print(json.dumps(hits, ensure_ascii=False, indent=2))
            return 0
        if args.command == "index":
            additional: tuple[Path, ...] = ()
            if not args.cards:
                additional = (
                    (DEFAULT_SUPPLEMENT, DEFAULT_EXPANDED)
                    if args.expanded
                    else (DEFAULT_SUPPLEMENT,)
                )
            with open_encoder(
                args.model_cache, args.encoder_python, fetch_model=args.fetch_model
            ) as (embedder, _):
                count = index_cards(
                    args.cards or DEFAULT_CARDS,
                    args.index_path,
                    embedder,
                    additional_cards=additional,
                )
            print(f"가구 상담 색인에 카드 {count}건이 있습니다. {args.index_path.resolve()}")
            return 0

        plan = (
            parse_plan(json.loads(args.layout.read_text(encoding="utf-8-sig")))
            if args.layout
            else None
        )
        state = Requirements()
        basket = QuoteRequest()
        with ExitStack() as resources:
            retriever = None
            for question in _questions(args.question):
                question = question.strip()
                if not question:
                    continue
                if len(question) > 2000:
                    raise ValueError("상담 질문을 1~2,000자로 입력해 주세요.")
                sizing_context = replace(state, active=True) if basket.active else state
                room = update_requirements(sizing_context, question).room_mm
                priced = quote_turn(
                    question,
                    basket,
                    company_id=args.company_id or INTERIOR_COMPANY_ID,
                    room_mm=room or (plan.room_mm if plan else None),
                    room_updated=room != state.room_mm,
                    physical_check=bool(purchase_topics(question)),
                )
                if priced is not None:
                    basket, answer = priced
                    if room is not None:
                        state = replace(state, active=True, room_mm=room)
                    print(f"\n상담> {answer}")
                    continue
                if args.company_id is not None:
                    policy = answer_policy(question, domain="interior", company_id=args.company_id)
                    if policy is not None:
                        print(f"\n상담> {policy['text']}")
                        for number, source in enumerate(policy["sources"], start=1):
                            print(format_policy_source(number, source))
                        continue
                if retriever is None:
                    retriever = resources.enter_context(
                        open_retriever(
                            args.index_path, args.model_cache, encoder_python=args.encoder_python
                        )
                    )
                    print(f"가구 상담 검색 방식: {retriever.mode}")
                reply = consult(question, retriever=retriever, state=state, plan=plan)
                state = reply.state
                print(f"\n상담> {reply.text}")
                for number, card in enumerate(reply.sources, start=1):
                    for source in card.sources:
                        print(f"[{number}] {source['title']} — {source['url']}")
        return 0
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        print(f"가구 상담 실행 실패: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
