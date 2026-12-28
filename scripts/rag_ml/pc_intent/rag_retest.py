"""같은 PC 근거 문단과 고정 질문으로 저장된 검색기들을 오프라인 비교한다."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid5

from prepare_v2 import InputIndex
from run import DATA, digest, dumps

ROOT = Path(__file__).resolve().parents[3]
RAG = ROOT / "data/rag"
S = RAG / "staging/2026-12-03-official-knowledge/full_experiment"
CACHE = ROOT / "backend/.cache"
V2 = CACHE / "dpr-v2-pc-torch-20261202"
E5 = CACHE / "st-finetune-e5-small-docker-20261202"
OUT = DATA.parent / "intent-rag-retest"
BANK = Path(__file__).with_name("rag_retest.tsv")
MODELS = {
    "dpr": RAG / "models/dpr_minilm_dual.npz",
    "v2": V2 / "dpr_minilm_dual.npz",
    "official": S / "hardware-dpr-minilm.npz",
    "e5": E5 / "onnx/model.onnx",
}


def hardware(path):
    with path.open(encoding="utf8") as stream:
        for line in stream:
            x = json.loads(line)
            if x.get("domain", "hardware") == "hardware":
                yield x


def corpus():
    from app.domains.hardware.pc_consultation.reviewed_documents import (
        manufacturer_points,
    )
    from app.domains.hardware.rag_sources import load_extended_hardware_points
    from app.rag.loader import load_corpus
    from app.rag.points import build_points

    existing = [
        *build_points(load_corpus()),
        *manufacturer_points(),
        *load_extended_hardware_points(),
    ]
    docs = [
        p.payload for p in existing if p.payload["verification_status"] == "verified"
    ]
    docs.extend(hardware(S / "chunks.jsonl"))
    if any(p.get("company_id") is not None for p in docs) or len(
        {p["chunk_key"] for p in docs}
    ) != len(docs):
        raise ValueError("공개 문단 범위 또는 고유 키 확인 필요")
    return sorted(docs, key=lambda x: x["chunk_key"])


def questions(docs):
    train = RAG / "training"
    history = [
        train / "consultation_domain_train.jsonl",
        train / "hardware_finetune_v2/train.jsonl",
        train / "hardware_finetune_v2/validation.jsonl",
        train / "interior_finetune_v2/train.jsonl",
        train / "interior_finetune_v2/validation.jsonl",
        RAG / "evaluation/consultation_40.jsonl",
        RAG / "evaluation/contrast_20.jsonl",
        *(S / (k + ".jsonl") for k in ("train", "validation", "holdout", "regression")),
    ]
    index = InputIndex()
    seen = set()
    for path in history:
        for line in path.read_text("utf8").splitlines():
            r = json.loads(line)
            index.insert({"turns": [r["question"]]}, reference=True)
            if path.name.endswith("train.jsonl"):
                seen.update(r["gold"])
    bank = []
    keys = {d["chunk_key"] for d in docs}
    for line in BANK.read_text("utf8").splitlines():
        short, q = line.split("\t")
        if short.startswith("HW19-"):
            gold = "BW20261119:CHK-" + short
        elif short.isupper():
            gold = "JINBONG:CHK-" + short
        else:
            gold = f"hardware:exp-pc-{short}:v1:c000"
        if gold not in keys or not index.insert({"turns": [q]}):
            raise ValueError("문단 없음 또는 질문 중복·유사 " + short)
        bank.append({"gold": gold, "question": q, "train_gold": gold in seen})
    if len(bank) != 106 or len({q["gold"] for q in bank}) != len(bank):
        raise ValueError("106개 질문과 서로 다른 정답 문단 필요")
    return bank


def evidence():
    dpr = json.loads((V2 / "training_and_comparison.json").read_bytes())
    e5 = json.loads((E5 / "training_report.json").read_bytes())
    extra = json.loads((S / "hardware-training.json").read_bytes())
    weights = {k: digest(p) for k, p in MODELS.items()}
    if weights != {
        "dpr": dpr["base_checkpoint_sha256"],
        "v2": dpr["candidate_checkpoint_sha256"],
        "official": extra["checkpoint_sha256"],
        "e5": e5["checkpoint_sha256"]["onnx/model.onnx"],
    }:
        raise ValueError("저장한 검색 모델 체크섬 불일치")
    counts = [
        len(list(hardware(RAG / "training/consultation_domain_train.jsonl"))),
        dpr["train_rows"],
        e5["train_examples"],
        extra["training_n"],
    ]
    if counts != [150, 888, 1051, 26]:
        raise ValueError("학습 기준 변경")
    return {"weights": weights, "train": counts, "bank": digest(BANK)}


def metrics(rows, rankings):
    if not rows or len(rows) != len(rankings):
        raise ValueError("순위 누락")
    ranks = []
    for row, order in zip(rows, rankings, strict=True):
        if len(set(order)) != len(order):
            raise ValueError("검색 결과 중복")
        ranks.append(order.index(row["gold"]) + 1 if row["gold"] in order else 0)
    return {
        "n": len(rows),
        "top1": ranks.count(1),
        "top3": sum(0 < r <= 3 for r in ranks),
        "mrr10": sum(1 / r for r in ranks if 0 < r <= 10) / len(rows),
    }


def e5_vectors(texts, queries):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(E5 / "onnx/tokenizer.json"))
    tok.enable_truncation(max_length=128)
    tok.enable_padding(pad_id=tok.token_to_id("<pad>"), pad_token="<pad>")
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 4
    model = ort.InferenceSession(
        str(MODELS["e5"]), opt, providers=["CPUExecutionProvider"]
    )

    def encode(values, prefix):
        result = []
        for i in range(0, len(values), 16):
            batch = tok.encode_batch([prefix + x for x in values[i : i + 16]])
            data = {
                "input_ids": np.asarray([a.ids for a in batch], dtype=np.int64),
                "attention_mask": np.asarray(
                    [a.attention_mask for a in batch], dtype=np.int64
                ),
            }
            result.extend(model.run(["sentence_embedding"], data)[0])
        return result

    return encode(texts, "passage: "), encode(queries, "query: ")


def rank(docs, queries):
    import numpy as np
    from app.rag.dual_adapter_dpr import DualAdapterDPR, unit_features
    from app.rag.embeddings import LocalEmbedder
    from app.rag.points import POINT_NAMESPACE, Point
    from app.rag.search import search

    keys = [x["chunk_key"] for x in docs]
    texts = [x["chunk_text"] for x in docs]
    base = LocalEmbedder(CACHE / "rag-model-cache", local_files_only=True)
    passages = unit_features(list(base.embed_documents(texts)))
    inputs = unit_features([base.embed_query(q) for q in queries])

    def dense(p, q):
        order = np.argsort(-(q @ p.T), axis=1, kind="stable")
        return [[keys[i] for i in row[:10]] for row in order]

    result = {"minilm": dense(passages, inputs)}
    for name in ("dpr", "v2", "official"):
        model = DualAdapterDPR.load(MODELS[name], embedder=base)
        dp = model.passage_adapter.forward(passages)[0]
        dq = model.query_adapter.forward(inputs)[0]
        result[name] = dense(dp, dq)
        if name == "dpr":
            points = [
                Point(uuid5(POINT_NAMESPACE, k), doc, tuple(vec))
                for k, doc, vec in zip(keys, docs, dp, strict=True)
            ]
            for mode in ("keyword", "hybrid"):
                result[mode] = [
                    [
                        hit.point.payload["chunk_key"]
                        for hit in search(
                            points,
                            q,
                            query_vector=v if mode == "hybrid" else None,
                            limit=10,
                        )
                    ]
                    for q, v in zip(queries, dq, strict=True)
                ]
    print("MiniLM, DPR, BM25, RRF 완료", file=sys.stderr, flush=True)
    p, q = e5_vectors(texts, queries)
    result["e5"] = dense(unit_features(p), unit_features(q))
    return result


def evaluate(check_only=False):
    spec = evidence()
    docs = corpus()
    rows = questions(docs)
    spec.update(
        documents=len(docs),
        corpus_sha256=hashlib.sha256(dumps(docs).encode()).hexdigest(),
    )
    path = OUT / "rag.json"
    if check_only:
        saved = json.loads(path.read_bytes())
        ranks = saved["ranking"]
    else:
        if path.exists():
            raise FileExistsError(path)
        print(
            "사전 검사",
            len(docs),
            len(rows),
            sum(r["train_gold"] for r in rows),
            flush=True,
        )
        # 별도 ONNX 환경에는 후보와 질문만 넘긴다. 정답은 호출자에 남긴다.
        proc = subprocess.run(
            [CACHE / "consultation-encoder/bin/python", "-B", __file__, "worker"],
            input=dumps([docs, [x["question"] for x in rows]]).encode(),
            stdout=subprocess.PIPE,
            check=True,
        )
        ranks = json.loads(proc.stdout)
    keys = {d["chunk_key"] for d in docs}
    if set(ranks) != {*MODELS, "minilm", "keyword", "hybrid"} or any(
        not set(order) <= keys or len(order) > 10
        for runs in ranks.values()
        for order in runs
    ):
        raise ValueError("검색 버전 또는 후보 오류")
    summary = {k: metrics(rows, orders) for k, orders in ranks.items()}
    result = {"spec": spec, "questions": rows, "ranking": ranks, "scores": summary}
    if check_only:
        if saved != result:
            raise ValueError("고정 시험 또는 재채점 결과 변경")
    else:
        OUT.mkdir(exist_ok=True)
        with path.open("x", encoding="utf8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    print(summary)


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        print(dumps(rank(*json.load(sys.stdin))))
    elif sys.argv[1:] in (["run"], ["verify"]):
        evaluate(sys.argv[1] == "verify")
    else:
        raise SystemExit("run 또는 verify")
