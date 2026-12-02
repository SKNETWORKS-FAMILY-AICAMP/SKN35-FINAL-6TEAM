"""Run domestic bedroom consultation or index its authored cards."""

import argparse
import json
import sys
from collections.abc import Iterator
from pathlib import Path

from app.rag.embeddings import LocalEmbedder

from .layout import parse_plan
from .requirements import Requirements
from .retrieval import (
    DEFAULT_CARDS,
    DEFAULT_INDEX,
    DEFAULT_MODEL_CACHE,
    index_cards,
    open_retriever,
)
from .service import consult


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
    index.add_argument("--cards", type=Path, default=DEFAULT_CARDS, help="상담 카드 JSONL")
    index.add_argument("--fetch-model", action="store_true", help="캐시에 모델이 없으면 다운로드")
    chat = commands.add_parser(
        "consult",
        help="침대·책상 배치 상담을 실행합니다.",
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
    for command in (index, chat):
        command.add_argument(
            "--index-path", type=Path, default=DEFAULT_INDEX, help="로컬 Qdrant 경로"
        )
        command.add_argument(
            "--model-cache", type=Path, default=DEFAULT_MODEL_CACHE, help="모델 캐시 경로"
        )
    args = parser.parse_args(argv)

    try:
        if args.command == "index":
            embedder = LocalEmbedder(
                cache_dir=args.model_cache, local_files_only=not args.fetch_model
            )
            count = index_cards(args.cards, args.index_path, embedder)
            print(f"가구 상담 색인에 카드 {count}건이 있습니다. {args.index_path.resolve()}")
            return 0

        plan = (
            parse_plan(json.loads(args.layout.read_text(encoding="utf-8-sig")))
            if args.layout
            else None
        )
        state = Requirements()
        with open_retriever(args.index_path, args.model_cache) as retriever:
            print(f"가구 상담 검색 방식: {retriever.mode}")
            for question in _questions(args.question):
                if not question.strip():
                    continue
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
