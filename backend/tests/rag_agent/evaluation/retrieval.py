"""Local search only. No answer generation or remote DB operations."""

from contextlib import contextmanager


def pc_search():
    from app.domains.hardware.pc_consultation import advisor, official_references

    _, ready = advisor._start_index()
    points, _, _ = ready.result(timeout=180)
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
def open_search(domain, cards=False):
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
        with ir.open_retriever() as engine:
            yield pair(engine, engine._store.evidence_points(filters))
