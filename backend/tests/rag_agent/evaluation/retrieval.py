"""Local search only. No answer generation or remote DB operations."""

import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def pc_search():
    import shutil

    from app.domains.hardware.pc_consultation import advisor, official_references
    from app.rag.embeddings import DEFAULT_CACHE

    (ROOT / "reports").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / "reports") as folder:
        cached = DEFAULT_CACHE / "pc-consultation-dpr-v1.npz"
        target = Path(folder) / cached.name
        if cached.is_file():
            shutil.copyfile(cached, target)
        # Never refresh the shared service vector cache from a test.
        original = advisor._production_document_vectors
        with patch.object(
            advisor,
            "_production_document_vectors",
            side_effect=lambda *a, **kw: original(*a, **kw, vector_path=target),
        ):
            _, ready = advisor._start_index()
            points, encoder, store = ready.result(timeout=300)
    if encoder is None or store is None:
        raise RuntimeError("PC DPR 혼합 검색 준비 실패. MiniLM 및 DPR 캐시 확인 필요")
    available = {p.payload["chunk_key"] for p in advisor._eligible(points, advisor._VERIFIED)}
    available.update(row["chunk_key"] for row, _, _ in official_references._profiles())
    available.add(official_references._thinkpad_memory_guide()["chunk_key"])

    def search(question):
        rows = official_references.retrieve(question)
        if rows is not None:
            return "official", [r["chunk_key"] for r in rows[:5]]
        mode, rows = advisor.search_passages(question, advisor._VERIFIED, limit=5, lookup_sku=True)
        return mode, [r["chunk_key"] for r in rows[:5]]

    return available, search


@contextmanager
def open_search(domain, cards=False, cache=None, vector=False):
    if vector:
        yield vector_search(domain)
        return
    if domain == "pc":
        yield pc_search()
        return
    from app.domains.interior.consultation import retrieval as ir
    from app.rag.search import _eligible

    filters = {"category": ir._CONSULTATION, "verification_status": ir._SOURCE_CHECKED}

    def pair(engine, points):
        def search(question):
            rows = engine.search(question, limit=5)
            return engine.mode, [r.key for r in rows]

        return {p.payload["chunk_key"] for p in points}, search

    if cards:
        corpus = ir._load_points(ir.DEFAULT_CARDS, ir.DEFAULT_SUPPLEMENT, ir.DEFAULT_EXPANDED)

        class Cards:
            def evidence_points(self, filters):
                return _eligible(corpus, filters)

        store = Cards()
        yield pair(ir.ConsultationRetriever(store, None), store.evidence_points(filters))
    else:
        cache = cache or ROOT / "reports/1217/.model-cache"
        if not cache.is_dir():
            raise FileNotFoundError("BGE 캐시가 필요합니다. --model-cache 경로를 지정하세요.")
        model, checkpoint, _ = ir.consultation_profile()
        if model != "bge-trained":
            raise ValueError("12월 21일 기준 bge-trained 모델 필요")
        (ROOT / "reports").mkdir(exist_ok=True)
        with TemporaryDirectory(dir=ROOT / "reports") as temp:
            index = Path(temp) / "index"
            with ir.open_encoder(cache, None, model=model) as (encoder, _):
                ir.index_cards(
                    ir.DEFAULT_CARDS,
                    index,
                    encoder,
                    additional_cards=(ir.DEFAULT_SUPPLEMENT, ir.DEFAULT_EXPANDED),
                    model_schema=ir.bge.model_schema(checkpoint),
                )
            with ir.open_retriever(index, cache) as engine:
                if engine._embedder is None:
                    raise RuntimeError("BGE 검색 준비 실패")
                yield pair(engine, engine._store.evidence_points(filters))


def check_route(case):
    """검증용 정책 조건만 주입하고 모델 요청 직전에 전달된 근거를 읽는다."""
    from app.domains.hardware.pc_consultation import advisor

    class Captured(Exception):
        pass

    evidence = []

    def capture(_key, request):
        evidence.extend(row["chunk_key"] for row in json.loads(request["input"])["evidence"])
        raise Captured

    context = {}
    if case["route"] == "policy":
        context = {"store_policy": {"status": {"shipping_fee": "unpublished"}, "passages": []}}
    with (
        patch.object(advisor, "provider_key", return_value=None),
        patch.object(advisor, "request_model", side_effect=capture),
        patch.object(advisor, "_retrieve", wraps=advisor._retrieve) as retrieve,
    ):
        try:
            advisor.advise(case["question"], context, [])
        except Captured:
            route = (
                "policy"
                if context
                else ("seller" if advisor.seller_topic(case["question"]) else "other")
            )
            return route, evidence, retrieve.call_count
    raise RuntimeError("모델 전달 직전 근거 확인 불가")


def vector_search(domain):
    """MiniLM 단독 비교용. 서비스 혼합 검색과 같은 지표로 따로 기록한다."""
    import numpy as np

    from app.rag.embeddings import LocalEmbedder

    if domain == "pc":
        from app.domains.hardware.pc_consultation import advisor

        points = advisor._eligible(advisor._load_production_points(), advisor._VERIFIED)
    else:
        from app.domains.interior.consultation import retrieval as ir
        from app.rag.search import _eligible

        points = _eligible(
            ir._load_points(ir.DEFAULT_CARDS, ir.DEFAULT_SUPPLEMENT, ir.DEFAULT_EXPANDED),
            {"category": ir._CONSULTATION, "verification_status": ir._SOURCE_CHECKED},
        )
    data = {p.payload["chunk_key"]: p.payload["chunk_text"] for p in points}
    encoder = LocalEmbedder(local_files_only=True)
    keys = list(data)
    matrix = np.array(list(encoder.embed_documents(list(data.values()))))
    matrix /= np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-10)

    def search(question):
        vector = np.array(encoder.embed_query(question))
        order = np.argsort(-(matrix @ vector), kind="stable")
        return "MiniLM cosine", [keys[i] for i in order[:5]]

    return set(keys), search
