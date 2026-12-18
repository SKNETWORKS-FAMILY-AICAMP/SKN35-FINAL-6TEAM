"""상담기의 실제 분기를 거쳐 생성 모델이 받을 정보만 별도 작업 폴더에 고정한다."""

import os
import sys
from contextlib import closing, contextmanager, nullcontext
from dataclasses import asdict
from itertools import batched
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from app.api import interior_consult as api
from app.domains.hardware.pc_consultation import advisor as pc
from app.domains.interior.consultation import generation
from app.domains.interior.consultation import retrieval as room
from app.domains.interior.consultation.encoder import open_encoder
from app.rag.dual_adapter_dpr import DualAdapterDPR
from app.rag.onnx_worker import open_onnx_worker
from app.rag.qdrant_store import QdrantStore
from cases import HERE, MODES, ROOT, dump, read, validate
from qdrant_client import QdrantClient

PYTHON = ROOT / "backend/.cache/consultation-encoder/bin/python"
CACHE = room.DEFAULT_MODEL_CACHE


class Search(QdrantStore):
    """키워드 결합을 끈 조건에서도 같은 회사·문서 필터와 순위 제한을 사용한다."""

    mode = "vector"

    def search(self, *args, **kwargs):
        return super().search(*args, mode=self.mode, **kwargs)


@contextmanager
def index(domain, tuned, points):
    with closing(QdrantClient(":memory:")) as client:
        if domain == "pc":
            with open_onnx_worker(PYTHON, CACHE) as worker:
                base = worker.embedder("minilm")
                model = (
                    DualAdapterDPR.load(pc._DPR_CHECKPOINT, embedder=base)
                    if tuned
                    else base
                )
                store = Search(
                    client, model_schema={"dense_dimensions": 384, "tuned": tuned}
                )
                vectors = (
                    v
                    for batch in batched(points, 128)
                    for v in model.embed_documents(
                        p.payload["chunk_text"] for p in batch
                    )
                )
                if store.upsert(points, vectors) != len(points):
                    raise ValueError("PC 문서 색인 누락")
                yield model, store
        else:
            profile = "bge-trained" if tuned else "bge-base"
            with open_encoder(CACHE, PYTHON, model=profile) as (model, info):
                if (
                    tuned
                    and info["checkpoint_sha256"]
                    != room.bge.model_schema()["checkpoint_sha256"]
                ):
                    raise ValueError("기본 BGE 체크포인트 불일치")
                store = Search(
                    client, model_schema={"dense_dimensions": 1024, "tuned": tuned}
                )
                vectors = model.embed_documents(p.payload["chunk_text"] for p in points)
                if store.upsert(points, vectors) != len(points):
                    raise ValueError("가구 문서 색인 누락")
                yield model, store


def pc_input(row, mode):
    (question,) = row["turns"]
    if mode == "off" or pc.seller_topic(question):
        return "none", [], []
    route, docs = pc._retrieve(question, {})
    if route == "hybrid" and mode != "hybrid":
        route = "vector"
    return route, [p["chunk_key"] for p in docs], docs


def room_input(row, mode, retriever):
    question = row["turns"][-1]
    history = [{"role": "user", "content": s} for s in row["turns"][:-1]]
    body = api.c.FurnitureMessageIn(question=question)

    # 매장별 상품·정책 DB는 모든 실험에서 제외한다. 답변 생성 직전에 실제로 선택된 카드만 기록한다.
    def collect(question, history, conditions, cards, *, facts, seller_sources):
        if seller_sources or (mode == "off" and cards):
            raise ValueError("평가 외부 자료 유입")
        data.update(
            conditions=conditions, facts=facts, cards=[asdict(c) for c in cards]
        )
        return "평가 입력 수집", []

    data = {}
    with (
        patch.object(api, "lookup_policy", return_value=None),
        patch.object(api, "build_quote_reply", return_value=None),
        patch.object(generation, "compose", side_effect=collect),
    ):
        api._answer(
            api.INTERIOR_COMPANY_ID,
            body,
            question,
            history,
            open_index=lambda: nullcontext(retriever),
        )
    keys = [c["key"] for c in data["cards"]]
    return ("none" if not keys else mode), keys, data


def prepare(folder, rows, domain, mode, points, model=None, store=None):
    if store:
        store.mode = "hybrid" if mode == "hybrid" else "vector"
    if mode in ("off", "keyword"):
        model = None
    os.environ["BUILDWISE_RERANKER"] = (
        "lexical" if mode in ("keyword", "hybrid") else "off"
    )
    retriever = room.ConsultationRetriever(store, model)
    if mode == "off":
        retriever.search = lambda *args, **kwargs: []
    results = []
    with patch.object(
        pc, "_index", return_value=(points, model, store if model else None)
    ):
        for row in rows:
            if row["domain"] != domain:
                continue
            start = perf_counter()
            route, keys, inputs = (
                pc_input(row, mode)
                if domain == "pc"
                else room_input(row, mode, retriever)
            )
            ms = round(1000 * (perf_counter() - start), 2)
            results.append(
                {
                    "id": row["id"],
                    "mode": mode,
                    "route": route,
                    "keys": keys,
                    "search_ms": ms,
                    "inputs": inputs,
                }
            )
    (folder / f"{domain}-{mode}.jsonl").write_text(
        "".join(map(dump, results)), encoding="utf-8"
    )
    print(domain, mode, len(results), sum(bool(x["keys"]) for x in results), flush=True)


def main(folder):
    rows = read(HERE / "cases.jsonl")
    validate(rows)
    folder.mkdir(exist_ok=True, parents=True)
    for domain in ("pc", "interior"):
        prepare(folder, rows, domain, MODES[0], [])
    for domain in ("interior", "pc"):
        points = (
            pc._load_production_points()
            if domain == "pc"
            else room._load_points(room.DEFAULT_CARDS, room.DEFAULT_SUPPLEMENT)
        )
        available = {p.payload["chunk_key"] for p in points}
        if any(set(r["gold"]) - available for r in rows if r["domain"] == domain):
            raise ValueError("원본 색인에 정답이 없습니다.")
        print(domain, len(points), "문서", flush=True)
        with index(domain, False, points) as (model, store):
            for mode in ("keyword", "base"):
                prepare(folder, rows, domain, mode, points, model, store)
        with index(domain, True, points) as (model, store):
            for mode in ("tuned", "hybrid"):
                prepare(folder, rows, domain, mode, points, model, store)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
