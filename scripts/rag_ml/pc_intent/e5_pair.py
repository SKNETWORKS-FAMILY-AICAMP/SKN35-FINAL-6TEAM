"""학습 기록에 남은 CPU 이미지에서 E5 학습 전후를 같은 PyTorch 실행 조건으로 비교한다."""

import json
import sys
from pathlib import Path


def rank_pair():
    import numpy as np
    import torch
    from sentence_transformers import SentenceTransformer

    docs, queries = json.load(sys.stdin)
    torch.set_num_threads(4)
    result = {}
    for name, path in (("before", sys.argv[2]), ("after", "/tuned")):
        model = SentenceTransformer(path, device="cpu", local_files_only=True)
        model.max_seq_length = 128
        model.eval()

        def encode(model, values, prefix):
            return model.encode(
                [prefix + x for x in values],
                batch_size=16,
                normalize_embeddings=True,
                show_progress_bar=False,
            ).astype(np.float64)

        p = encode(model, list(docs.values()), "passage: ")
        q = encode(model, queries, "query: ")
        if not np.isfinite(p).all() or not np.isfinite(q).all():
            raise ValueError("임베딩 오류")
        keys = list(docs)
        result[name] = [
            [keys[i] for i in order[:10]]
            for order in np.argsort(-(q @ p.T), axis=1, kind="stable")
        ]
        print(name, len(p), len(q), file=sys.stderr, flush=True)
        del model
    print(json.dumps(result))


def evaluate(verify):
    import hashlib
    import subprocess

    from rag_retest import CACHE, E5, OUT, corpus, digest, dumps, metrics, questions

    report = json.loads((E5 / "training_report.json").read_bytes())
    hub = CACHE / "rag-finetune-hf/models--intfloat--multilingual-e5-small"
    rev = report["config"]["revision"]
    tuned = E5 / "best_model"
    weights = hub / "snapshots" / rev / "model.safetensors"
    if (
        digest(weights) != weights.resolve().name
        or digest(tuned / "model.safetensors")
        != report["checkpoint_sha256"]["best_model/model.safetensors"]
    ):
        raise ValueError("E5 체크포인트 확인 필요")
    data = corpus()
    docs = {p["chunk_key"]: p["chunk_text"] for p in data}
    bank = questions(data)
    old = json.loads((OUT / "rag.json").read_bytes())
    if (
        bank != old["questions"]
        or old["spec"]["corpus_sha256"]
        != hashlib.sha256(dumps(data).encode()).hexdigest()
    ):
        raise ValueError("기존 시험과 질문 또는 문단 불일치")
    path = OUT / "rag-e5.json"
    if verify:
        saved = json.loads(path.read_bytes())
        runs = saved["ranking"]
    else:
        if path.exists():
            raise FileExistsError(path)
        cmd = [
            "docker",
            "run",
            "--pull",
            "never",
            "--rm",
            "-i",
            "--network",
            "none",
            "--cpus",
            "4",
            "-e",
            "HF_HUB_OFFLINE=1",
            "-e",
            "TRANSFORMERS_OFFLINE=1",
            "-v",
            f"{hub}:/hub:ro",
            "-v",
            f"{tuned}:/tuned:ro",
            "-v",
            f"{Path(__file__).resolve()}:/compare.py:ro",
            report["docker"]["image_id"],
            "python",
            "-B",
            "/compare.py",
            "worker",
            f"/hub/snapshots/{rev}",
        ]
        proc = subprocess.run(
            cmd,
            input=dumps([docs, [q["question"] for q in bank]]).encode(),
            stdout=subprocess.PIPE,
            check=True,
        )
        runs = json.loads(proc.stdout)
    if set(runs) != {"before", "after"} or any(
        len(top) != 10 or not set(top) <= docs.keys()
        for v in runs.values()
        for top in v
    ):
        raise ValueError("검색 순위 오류")
    scores = {name: metrics(bank, orders) for name, orders in runs.items()}
    result = {"reference": digest(OUT / "rag.json"), "ranking": runs, "scores": scores}
    if verify:
        if saved != result:
            raise ValueError("비교 결과 변경")
    else:
        with path.open("x", encoding="utf8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    print(scores, "ONNX 대조", old["scores"]["e5"])


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        rank_pair()
    elif sys.argv[1:] in (["run"], ["verify"]):
        evaluate(sys.argv[1] == "verify")
    else:
        raise SystemExit("run 또는 verify")
