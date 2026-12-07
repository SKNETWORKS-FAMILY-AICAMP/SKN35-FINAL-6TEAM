"""봉인한 가구 상담 평가셋을 실제 모델과 상담 서비스로 재생한다."""

import argparse
import json
import subprocess
import sys
import unicodedata
from contextlib import closing, contextmanager
from functools import lru_cache
from hashlib import file_digest, sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FROZEN = HERE / "고정평가"
BGE_REVISION = "25b9af8e87a38eb120cfe87125383677b9cd309e"
BGE_FILES = {
    "model_int8.onnx": "2237f770aad5c71bbc1fc2d361a57f9a37400574cc9eff32626f0cdb49234730",
    "tokenizer.json": "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790",
}
DPR_PATH = (
    ROOT
    / "data/rag/staging/2026-12-03-official-knowledge/interior_dpr_official_blind/official-dpr.npz"
)
MODELS = ("MiniLM", "DPR", "BGE-M3")


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def read_jsonl(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def write_outputs(rows, metrics):
    result = HERE / "질문별_모델비교.jsonl"
    pending = result.with_suffix(".tmp")
    pending.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    pending.replace(result)
    (HERE / "모델비교_지표.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def question_key(text):
    normalized = " ".join(unicodedata.normalize("NFKC", text).split()).casefold()
    return sha256(normalized.encode()).hexdigest()


def bge_worker(folder):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    for name, expected in BGE_FILES.items():
        if digest(folder / name) != expected:
            raise ValueError(f"BGE-M3 배포 파일의 해시가 다릅니다: {name}")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(
        str(folder / "model_int8.onnx"), options, providers=["CPUExecutionProvider"]
    )
    output_names = {output.name for output in session.get_outputs()}
    output_name = (
        "sentence_embedding"
        if "sentence_embedding" in output_names
        else "last_hidden_state"
    )
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=8192)
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
    print(
        json.dumps(
            {"onnxruntime": ort.__version__, "provider": session.get_providers()[0]}
        ),
        flush=True,
    )
    for line in sys.stdin:
        batch = tokenizer.encode_batch(json.loads(line))
        (vectors,) = session.run(
            [output_name],
            {
                "input_ids": np.array([row.ids for row in batch], dtype=np.int64),
                "attention_mask": np.array(
                    [row.attention_mask for row in batch], dtype=np.int64
                ),
            },
        )
        if output_name == "last_hidden_state":
            # BAAI의 1_Pooling 구성은 첫 토큰 벡터를 dense 임베딩으로 사용한다.
            vectors = vectors[:, 0]
        if vectors.shape != (len(batch), 1024) or not np.isfinite(vectors).all():
            raise ValueError("BGE-M3 문장 벡터의 모양이나 값이 올바르지 않습니다.")
        print(json.dumps(vectors.tolist()), flush=True)


@contextmanager
def open_bge(python, folder):
    command = [
        str(python),
        "-B",
        str(Path(__file__).resolve()),
        "bge-worker",
        str(folder),
    ]
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as worker:

        def encode(texts):
            print(json.dumps(texts, ensure_ascii=False), file=worker.stdin, flush=True)
            return read()

        def read():
            line = worker.stdout.readline()
            if not line:
                raise RuntimeError("BGE-M3 실행 프로세스의 응답이 끊겼습니다.")
            return json.loads(line)

        try:
            yield encode, read()
        finally:
            worker.stdin.close()


def replay(name, encode_documents, encode_query, questions, documents, schema):
    from app.domains.interior.consultation import retrieval
    from app.domains.interior.consultation.service import consult
    from app.rag.qdrant_store import QdrantStore
    from app.rag.reranker import create_reranker
    from qdrant_client import QdrantClient

    class Encoder:
        @staticmethod
        @lru_cache(maxsize=512)
        def embed_query(text):
            return encode_query(text)

    class TracedRetriever(retrieval.ConsultationRetriever):
        def search(self, query, *, topics=(), limit=3):
            cards = super().search(query, topics=topics, limit=limit)
            self.calls.append(
                {"topics": list(topics), "ids": [card.key for card in cards]}
            )
            return cards

    points = retrieval._load_points(
        retrieval.DEFAULT_CARDS, retrieval.DEFAULT_SUPPLEMENT
    )
    for row in documents:
        points.append(
            retrieval._card_point(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "text": row["text"],
                    "category": "침실 상담",
                    "topics": row.get("topics", [row["source_group"]]),
                    "sources": [
                        {
                            "title": row["title"],
                            "url": row["url"],
                            "role": "원본 근거",
                            "locator": row["locator"],
                        }
                    ],
                }
            )
        )
    filters = {"category": "침실 상담", "verification_status": "source_checked"}
    with closing(QdrantClient(":memory:")) as client:
        store = QdrantStore(client, model_schema=schema)
        texts = [point.payload["chunk_text"] for point in points]
        count = store.upsert(points, encode_documents(texts))
        if count != len(points):
            raise ValueError(f"{name} 색인에 중복 ID가 있습니다.")
        retriever = TracedRetriever(
            store, Encoder(), reranker=create_reranker("lexical")
        )
        results = {}
        for row in questions:
            query = row["question"]
            vector = retriever._embedder.embed_query(query)
            rankings = {
                mode: [
                    {
                        "id": hit.payload["chunk_key"],
                        "url": hit.payload["source_url"],
                        "score": float(hit.score),
                    }
                    for hit in store.search(
                        query, vector, mode=mode, filters=filters, limit=5
                    )
                ]
                for mode in ("vector", "hybrid")
            }
            retriever.calls = []
            reply = consult(query, retriever=retriever)
            results[row["id"]] = {
                **rankings,
                "answer": reply.text,
                "status": reply.status,
                "sources": [
                    {**source, "id": card.key, "card_title": card.title}
                    for card in reply.sources
                    for source in card.sources
                ],
                "topic_searches": retriever.calls,
            }
        corpus = {
            point.payload["chunk_key"]: point.payload["source_url"] for point in points
        }
        return results, corpus, len(store.evidence_points(filters))


def score(output, label, documents):
    gold = set(label["gold"])
    for mode in ("vector", "hybrid"):
        ranked = [hit["id"] for hit in output[mode]]
        output[mode + "_evaluation"] = (
            None
            if not gold
            else {
                "hit_at_1": bool(gold.intersection(ranked[:1])),
                "hit_at_3": bool(gold.intersection(ranked[:3])),
                "recall_at_3": len(gold.intersection(ranked[:3])) / len(gold),
            }
        )
    cited = {
        source["id"]
        for source in output["sources"]
        if source["id"] in gold and source["url"] == documents[source["id"]]["url"]
    }
    answer = "".join(unicodedata.normalize("NFKC", output["answer"]).casefold().split())
    facts = [
        any("".join(value.casefold().split()) in answer for value in options)
        for options in label["checks"]
    ]
    output["answer_evaluation"] = {
        "matched_source_ids": sorted(cited),
        "all_required_sources": cited == gold if gold else None,
        "fact_checks": facts,
        "all_fact_checks": all(facts) if facts else None,
        "supported_answer": bool(facts) and all(facts) and cited == gold
        if gold
        else None,
        "withheld_without_evidence": not output["sources"]
        and output["status"] in {"insufficient", "out_of_scope"}
        if not gold
        else None,
    }


def summarize(rows, name):
    answerable = [row["results"][name] for row in rows if row["gold"]]
    unanswerable = [row["results"][name] for row in rows if not row["gold"]]
    summary = {
        mode: {
            key: sum(item[mode + "_evaluation"][key] for item in answerable)
            for key in ("hit_at_1", "hit_at_3", "recall_at_3")
        }
        for mode in ("vector", "hybrid")
    }
    for mode in ("vector", "hybrid"):
        summary[mode]["recall_at_3"] /= len(answerable)
    for key in ("all_required_sources", "all_fact_checks", "supported_answer"):
        summary[key] = sum(
            item["answer_evaluation"][key] is True for item in answerable
        )
    summary["withheld_without_evidence"] = sum(
        item["answer_evaluation"]["withheld_without_evidence"] for item in unanswerable
    )
    return summary


def main():
    if sys.argv[1:2] == ["bge-worker"]:
        bge_worker(Path(sys.argv[2]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encoder-python", required=True, type=Path)
    parser.add_argument("--bge-dir", required=True, type=Path)
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT / "backend"))
    from app.domains.interior.consultation.encoder import open_encoder
    from app.domains.interior.consultation.retrieval import (
        DEFAULT_CARDS,
        DEFAULT_MODEL_CACHE,
        DEFAULT_SUPPLEMENT,
    )
    from app.rag.dual_adapter_dpr import DualAdapterDPR
    from app.rag.embeddings import LocalEmbedder

    seal = json.loads((FROZEN / "봉인.json").read_text(encoding="utf-8"))
    frozen_files = {"문서.jsonl", "질문.jsonl", "정답.jsonl"}
    if not frozen_files <= seal["sha256"].keys() or any(
        digest(FROZEN / filename) != seal["sha256"][filename]
        for filename in frozen_files
    ):
        raise ValueError("고정 평가셋이 봉인 해시와 일치하지 않습니다.")
    questions = read_jsonl(FROZEN / "질문.jsonl")
    documents = read_jsonl(FROZEN / "문서.jsonl")
    keys = {row["id"]: question_key(row["question"]) for row in questions}
    if len(set(keys.values())) != len(questions):
        raise ValueError("고정 평가셋에 중복 질문 ID 또는 본문이 있습니다.")

    outcomes = {}
    schemas = {"MiniLM": LocalEmbedder.profile.model_schema()}
    schemas["DPR"] = {**schemas["MiniLM"], "adapter_sha256": digest(DPR_PATH)}
    schemas["BGE-M3"] = {
        "embedding_model": "BAAI/bge-m3",
        "embedding_revision": BGE_REVISION,
        "repository": "onnx-community/bge-m3-ONNX",
        "dense_dimensions": 1024,
        "token_limit": 8192,
        "precision": "int8 weights",
    }
    with open_encoder(DEFAULT_MODEL_CACHE, args.encoder_python, model="minilm") as (
        mini,
        mini_runtime,
    ):
        input_lengths = mini.token_report(
            {
                row["id"]: {"chunk_text": f"{row['title']}\n{row['text']}"}
                for row in documents
            }
        )
        dpr = DualAdapterDPR.load(DPR_PATH, embedder=mini)
        for name, encoder in (("MiniLM", mini), ("DPR", dpr)):
            outcomes[name], model_corpus, model_eligible = replay(
                name,
                encoder.embed_documents,
                encoder.embed_query,
                questions,
                documents,
                schemas[name],
            )
            if name == "MiniLM":
                corpus, eligible = model_corpus, model_eligible
            elif corpus != model_corpus or eligible != model_eligible:
                raise ValueError("MiniLM과 DPR의 검색 대상이 다릅니다.")
            print(f"{name}: {len(outcomes[name])}개 상담 실행 완료", flush=True)
    with open_bge(args.encoder_python, args.bge_dir) as (
        bge,
        bge_runtime,
    ):
        outcomes["BGE-M3"], bge_corpus, bge_eligible = replay(
            "BGE-M3",
            bge,
            lambda text: bge([text])[0],
            questions,
            documents,
            schemas["BGE-M3"],
        )
    if corpus != bge_corpus or eligible != bge_eligible:
        raise ValueError("모델별 검색 대상이 다릅니다.")
    print(f"BGE-M3: {len(outcomes['BGE-M3'])}개 상담 실행 완료", flush=True)

    if digest(FROZEN / "정답.jsonl") != seal["sha256"]["정답.jsonl"]:
        raise ValueError("실행 도중 고정 정답 파일이 변경되었습니다.")
    labels = {row["id"]: row for row in read_jsonl(FROZEN / "정답.jsonl")}
    documents_by_id = {row["id"]: row for row in documents}
    if keys.keys() != labels.keys() or any(
        not set(label["gold"]) <= documents_by_id.keys() for label in labels.values()
    ):
        raise ValueError("질문과 정답, 원문 문서의 ID가 일치하지 않습니다.")
    results = []
    for row in questions:
        key = row["id"]
        label = labels[key]
        answer = {name: outcomes[name][key] for name in MODELS}
        for output in answer.values():
            score(output, label, documents_by_id)
        results.append({**row, **label, "question_key": keys[key], "results": answer})
    metrics = {
        "sealed_sha256": seal["sha256"],
        "indexed_documents": len(corpus),
        "eligible_documents": eligible,
        "baseline_cards": {
            path.name: digest(path) for path in (DEFAULT_CARDS, DEFAULT_SUPPLEMENT)
        },
        "answerable": sum(bool(row["gold"]) for row in results),
        "unanswerable": sum(not row["gold"] for row in results),
        "schema": schemas,
        "new_documents_minilm_token_report": input_lengths,
        "runtime": {"MiniLM/DPR": mini_runtime, "BGE-M3": bge_runtime},
        "models": {name: summarize(results, name) for name in MODELS},
    }
    write_outputs(results, metrics)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
