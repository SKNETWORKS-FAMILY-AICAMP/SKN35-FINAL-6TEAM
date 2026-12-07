"""Run the app and a read-only RAG preview on loopback."""

import argparse
import logging
import os
from pathlib import Path
from typing import Literal

import uvicorn
from app.contracts.interior_consult import FurnitureMemory
from fastapi import HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

_REPO = Path(__file__).resolve().parents[2]
_PAGE = Path(__file__).with_suffix(".html")
_LOG = logging.getLogger(__name__)


class PreviewMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1200)


class SearchInput(BaseModel):
    lane: Literal["pc", "consultation", "official", "interior-answer"]
    question: str = Field(min_length=1, max_length=500)
    history: list[PreviewMessage] = Field(default_factory=list, max_length=24)
    memory: FurnitureMemory | None = None


def _pc_results(question: str) -> tuple[str, list[dict]]:
    from app.domains.hardware.pc_consultation import advisor

    mode, passages = advisor.search_passages(question, advisor._VERIFIED, limit=3)
    if mode != "hybrid":
        raise RuntimeError("PC DPR 검색기가 준비되지 않았습니다.")
    results = []
    for passage in passages:
        metadata = passage["metadata"]
        title = passage["source_title"]
        source = {
            "title": title,
            "url": metadata.get("evidence_url") or passage["source_url"],
            "edition": metadata.get("source_edition"),
            "position": metadata.get("related_section"),
            "license": metadata.get("license"),
            "license_url": metadata.get("license_url"),
        }
        results.append(
            {
                "key": passage["chunk_key"],
                "title": title,
                "text": passage["chunk_text"][:480],
                "sources": [source],
            }
        )
    return "PC DPR · 하이브리드 검색", results


def _interior_results(
    question: str, lane: Literal["consultation", "official"]
) -> tuple[str, list[dict]]:
    from app.domains.interior.consultation.dpr_preview import search_preview

    label = (
        "인테리어 상담 DPR · 조건 분석 · BGE"
        if lane == "consultation"
        else "인테리어 공식 문서 DPR · BGE"
    )
    return label, [
        {
            "key": hit.key,
            "title": hit.title,
            "text": hit.text[:480],
            "sources": hit.sources,
        }
        for hit in search_preview(question, lane=lane, limit=3)
    ]


def _interior_answer(question: str, request: SearchInput) -> dict:
    from app.api.interior_consult import _answer
    from app.contracts.interior_consult import FurnitureMessageIn
    from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID

    reply = _answer(
        INTERIOR_COMPANY_ID, FurnitureMessageIn(question=question), question,
        [row.model_dump() for row in request.history], request.memory,
    )
    return {
        "mode": "인테리어 상담 답변",
        "answer": reply.text,
        "memory": reply.memory.model_dump(mode="json", exclude_none=True),
        "results": [
            {"title": source.title, "sources": [source.model_dump()]}
            for source in reply.sources
        ],
    }


def create_preview_app():
    from app.main import create_app

    app = create_app()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.get("/rag-preview", response_class=HTMLResponse, include_in_schema=False)
    def page() -> str:
        return _PAGE.read_text(encoding="utf-8")

    @app.post("/rag-preview/search", include_in_schema=False)
    def preview_search(request: SearchInput) -> dict:
        question = request.question.strip()
        if not question:
            raise HTTPException(422, "질문을 입력해 주세요.")
        try:
            if request.lane == "interior-answer":
                return _interior_answer(question, request)
            if request.lane == "pc":
                mode, results = _pc_results(question)
            else:
                mode, results = _interior_results(question, request.lane)
        except (ImportError, OSError, RuntimeError, TimeoutError, ValueError):
            _LOG.exception("로컬 RAG 검색 실패 (%s)", request.lane)
            raise HTTPException(
                503, "검색기를 준비하지 못했습니다. 로컬 서버 로그를 확인해 주세요."
            ) from None
        return {"mode": mode, "results": results}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="BUILDWISE 로컬 RAG 테스트")
    parser.add_argument("--encoder-python", required=True, type=Path)
    parser.add_argument(
        "--vectors-dir", default=_REPO / "backend/.cache/rag-preview", type=Path
    )
    args = parser.parse_args()
    if not args.encoder_python.is_file():
        parser.error("ONNX 인코더 Python 경로를 확인해 주세요.")
    os.environ["BUILDWISE_RAG_LOCAL_PREVIEW"] = "1"
    os.environ["BUILDWISE_RAG_ENCODER_PYTHON"] = str(args.encoder_python.absolute())
    os.environ["BUILDWISE_RAG_PREVIEW_VECTORS_DIR"] = str(args.vectors_dir.absolute())
    os.environ["PARTS_MYSQL_HOST"] = "127.0.0.1"
    os.environ["BUILDWISE_RECORDER"] = "off"
    uvicorn.run(create_preview_app(), host="127.0.0.1", port=8010)


if __name__ == "__main__":
    main()
