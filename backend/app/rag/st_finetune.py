"""PyTorch / Sentence-Transformers fine-tuning pipeline with hard negatives and ONNX export."""

import argparse
import json
import logging
import math
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any

import numpy as np

from app.core.config import REPO_ROOT
from app.rag.dataset_builder import TripletExample, read_triplets, text_fingerprint

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class STFinetuneConfig:
    """Hyperparameters for bi-encoder contrastive fine-tuning with hard negatives."""

    base_model: str = "intfloat/multilingual-e5-large"
    epochs: int = 3
    batch_size: int = 16
    lr: float = 2e-5
    warmup_ratio: float = 0.1
    weight_decay: float = 0.01
    max_seq_length: int = 256
    temperature: float = 0.05
    use_lora: bool = False
    lora_rank: int = 16
    lora_alpha: int = 32
    lora_dropout: float = 0.05
    seed: int = 20261202
    export_onnx: bool = True
    revision: str | None = None
    local_files_only: bool = False

    def __post_init__(self) -> None:
        if self.epochs < 1 or self.batch_size < 1 or self.max_seq_length < 16:
            raise ValueError("epochs, batch_size, max_seq_length 설정값을 확인해 주세요.")
        if not (0 < self.lr < 1 and 0 < self.temperature <= 1.0 and 0 <= self.warmup_ratio < 1):
            raise ValueError("lr, temperature, warmup_ratio 범위를 확인해 주세요.")


def resolve_prefixes(model_name: str) -> tuple[str, str]:
    """Return (query_prefix, passage_prefix) required by the target backbone family."""
    lowered = model_name.casefold()
    if "e5" in lowered:
        return ("query: ", "passage: ")
    return ("", "")


def build_triplet_records(
    examples: Sequence[TripletExample],
    passage_texts: Mapping[str, str],
    *,
    query_prefix: str = "",
    passage_prefix: str = "",
) -> list[dict[str, str]]:
    """Format supervised TripletExample rows into (anchor, positive, negative) text triples."""
    records: list[dict[str, str]] = []
    for ex in examples:
        if ex.negative not in passage_texts:
            raise ValueError(f"{ex.id}: negative 문단 본문이 없습니다: {ex.negative}")
        neg_text = f"{passage_prefix}{passage_texts[ex.negative]}"
        neg_fingerprint = text_fingerprint(neg_text)
        anchor = f"{query_prefix}{ex.question}"
        for gold_key in ex.gold:
            if gold_key not in passage_texts:
                raise ValueError(f"{ex.id}: gold 문단 본문이 없습니다: {gold_key}")
            positive = f"{passage_prefix}{passage_texts[gold_key]}"
            if text_fingerprint(positive) == neg_fingerprint:
                raise ValueError(f"{ex.id}: 정답과 오답 문단의 본문이 같습니다.")
            records.append(
                {
                    "id": ex.id,
                    "anchor": anchor,
                    "positive": positive,
                    "negative": neg_text,
                }
            )
    if not records:
        raise ValueError("변환된 학습 트리플렛이 없습니다.")
    return records


def _training_batches(
    records: list[dict[str, str]], batch_size: int, rng: np.random.Generator
) -> list[list[dict[str, str]]]:
    """Avoid treating a repeated query or known relevant passage as an in-batch negative."""
    fingerprints = [
        (
            text_fingerprint(row["anchor"]),
            text_fingerprint(row["positive"]),
            text_fingerprint(row["negative"]),
        )
        for row in records
    ]
    positives: dict[str, set[str]] = defaultdict(set)
    for anchor, positive, _ in fingerprints:
        positives[anchor].add(positive)

    batches: list[list[dict[str, str]]] = []
    batch_texts: list[set[str]] = []
    for index in rng.permutation(len(records)):
        row = records[index]
        anchor, _, negative = fingerprints[index]
        texts = {anchor, negative, *positives[anchor]}
        for batch, used in zip(batches, batch_texts, strict=True):
            if len(batch) < batch_size and texts.isdisjoint(used):
                batch.append(row)
                used.update(texts)
                break
        else:
            batches.append([row])
            batch_texts.append(texts)
    return batches


def _unit_rows(matrix: Any) -> np.ndarray:
    arr = np.asarray(matrix, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[0] == 0 or not np.isfinite(arr).all():
        raise ValueError("유효한 2차원 임베딩 행렬이 필요합니다.")
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    return arr / np.maximum(norms, 1e-12)


def evaluate_encoder_ir(
    encode_queries: Callable[[list[str]], Any],
    encode_passages: Callable[[list[str]], Any],
    examples: Sequence[TripletExample],
    passage_texts: Mapping[str, str],
    *,
    query_prefix: str = "",
    passage_prefix: str = "",
) -> dict[str, float]:
    """Compute MRR@10, nDCG@10, Recall@1/@3/@5, and Hard-Negative Win Rate over passage_texts."""
    if not examples:
        raise ValueError("평가 문항이 비어 있습니다.")
    keys = sorted(passage_texts)
    key_to_idx = {k: i for i, k in enumerate(keys)}
    for example in examples:
        if not example.gold or set([*example.gold, example.negative]) - key_to_idx.keys():
            raise ValueError(f"{example.id}: 평가에 필요한 정답·오답 문단이 없습니다.")

    doc_inputs = [f"{passage_prefix}{passage_texts[k]}" for k in keys]
    query_inputs = [f"{query_prefix}{ex.question}" for ex in examples]
    doc_vecs = _unit_rows(encode_passages(doc_inputs))
    query_vecs = _unit_rows(encode_queries(query_inputs))
    sims = query_vecs @ doc_vecs.T

    mrr10 = 0.0
    ndcg10 = 0.0
    recalls = dict.fromkeys((1, 3, 5), 0.0)
    wins = 0

    for row_idx, ex in enumerate(examples):
        scores = sims[row_idx]
        ranked_indices = np.argsort(-scores, kind="stable")
        gold_indices = {key_to_idx[k] for k in ex.gold}
        neg_idx = key_to_idx[ex.negative]

        best_gold_score = max(float(scores[idx]) for idx in gold_indices)
        if best_gold_score > float(scores[neg_idx]):
            wins += 1

        for k in recalls:
            recalls[k] += len(gold_indices.intersection(ranked_indices[:k])) / len(gold_indices)
        first_rank = next(
            (rank for rank, idx in enumerate(ranked_indices[:10], start=1) if idx in gold_indices),
            None,
        )
        if first_rank is not None:
            mrr10 += 1.0 / first_rank

        top10 = ranked_indices[:10]
        dcg = sum(1.0 / math.log2(pos + 2) for pos, idx in enumerate(top10) if idx in gold_indices)
        ideal_hits = min(len(gold_indices), 10)
        idcg = sum(1.0 / math.log2(pos + 2) for pos in range(ideal_hits))
        if idcg > 0:
            ndcg10 += dcg / idcg

    n = len(examples)
    return {
        "questions": float(n),
        "passages": float(len(keys)),
        "recall_at_1": recalls[1] / n,
        "recall_at_3": recalls[3] / n,
        "recall_at_5": recalls[5] / n,
        "mrr_at_10": mrr10 / n,
        "ndcg_at_10": ndcg10 / n,
        "hard_negative_win_rate": wins / n,
    }


def export_st_to_onnx(model: Any, onnx_dir: Path, *, max_seq_length: int = 256) -> dict[str, Any]:
    """Export and verify the trained model's pooled and normalized sentence embeddings."""
    import onnxruntime as ort
    import torch

    class SentenceEmbedding(torch.nn.Module):
        def __init__(self, encoder):
            super().__init__()
            self.encoder = encoder

        def forward(self, input_ids, attention_mask, token_type_ids=None):
            features = {"input_ids": input_ids, "attention_mask": attention_mask}
            if token_type_ids is not None:
                features["token_type_ids"] = token_type_ids
            result = self.encoder(features)["sentence_embedding"]
            return torch.nn.functional.normalize(result, dim=1)

    onnx_dir = Path(onnx_dir)
    onnx_dir.mkdir(parents=True, exist_ok=True)
    model.max_seq_length = max_seq_length
    tokenizer = model[0].tokenizer
    tokenizer.model_max_length = max_seq_length
    tokenizer.save_pretrained(str(onnx_dir))
    model[0].auto_model.config.save_pretrained(str(onnx_dir))
    encoder = SentenceEmbedding(model.to("cpu")).eval()

    samples = (["query: 샘플 질문입니다.", "passage: 샘플 본문입니다."], ["query: 치수"])
    sample = model.tokenize(samples[0])
    input_names = [
        key for key in ("input_ids", "attention_mask", "token_type_ids") if key in sample
    ]
    inputs = tuple(sample[key] for key in input_names)
    dynamic_axes = {key: {0: "batch", 1: "sequence"} for key in input_names}
    dynamic_axes["sentence_embedding"] = {0: "batch"}

    onnx_file = onnx_dir / "model.onnx"
    with torch.no_grad():
        torch.onnx.export(
            encoder,
            inputs,
            str(onnx_file),
            input_names=input_names,
            output_names=["sentence_embedding"],
            dynamic_axes=dynamic_axes,
            opset_version=17,
        )
    session = ort.InferenceSession(str(onnx_file), providers=["CPUExecutionProvider"])
    session_inputs = [item.name for item in session.get_inputs()]
    max_abs_difference = 0.0
    for texts in samples:
        tokens = model.tokenize(texts)
        (exported,) = session.run(None, {key: tokens[key].numpy() for key in session_inputs})
        expected = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        np.testing.assert_allclose(exported, expected, rtol=1e-3, atol=5e-5)
        max_abs_difference = max(max_abs_difference, float(np.max(np.abs(exported - expected))))
    return {
        "exported": True,
        "onnx_path": str(onnx_file),
        "size_bytes": onnx_file.stat().st_size,
        "inputs": session_inputs,
        "output": "sentence_embedding",
        "max_seq_length": max_seq_length,
        "max_abs_pytorch_difference": max_abs_difference,
        "onnxruntime": ort.__version__,
    }


def run_sentence_transformer_finetune(
    train_rows: Sequence[TripletExample],
    val_rows: Sequence[TripletExample],
    passage_texts: Mapping[str, str],
    output_dir: Path,
    *,
    config: STFinetuneConfig | None = None,
) -> dict[str, Any]:
    """Fine-tune a SentenceTransformer bi-encoder with MultipleNegativesRankingLoss."""
    try:
        import torch
        from sentence_transformers import SentenceTransformer, losses
        from transformers import get_linear_schedule_with_warmup, set_seed
    except ImportError as exc:
        raise RuntimeError(
            "PyTorch 및 sentence-transformers가 설치된 학습 환경(Python 3.12 / Docker)에서 실행해 주세요."
        ) from exc

    cfg = config or STFinetuneConfig()
    q_prefix, p_prefix = resolve_prefixes(cfg.base_model)
    triples = build_triplet_records(
        train_rows, passage_texts, query_prefix=q_prefix, passage_prefix=p_prefix
    )
    build_triplet_records(val_rows, passage_texts)
    rng = np.random.default_rng(cfg.seed)
    epoch_batches = [_training_batches(triples, cfg.batch_size, rng) for _ in range(cfg.epochs)]
    set_seed(cfg.seed, deterministic=True)

    out = Path(output_dir)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"기존 훈련 결과를 보존하려면 빈 출력 폴더를 지정해 주세요: {out}")
    out.mkdir(parents=True, exist_ok=True)

    device = (
        "cuda"
        if torch.cuda.is_available()
        else "mps"
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available()
        else "cpu"
    )
    model = SentenceTransformer(
        cfg.base_model,
        device=device,
        revision=cfg.revision,
        local_files_only=cfg.local_files_only,
        model_kwargs={"attn_implementation": "eager", "use_safetensors": True},
    )
    model.max_seq_length = cfg.max_seq_length
    runtime = {name: version(name) for name in ("torch", "sentence-transformers", "transformers")}

    if cfg.use_lora:
        from peft import (
            LoraConfig,
            TaskType,
            get_peft_model,
            get_peft_model_state_dict,
            set_peft_model_state_dict,
        )

        runtime["peft"] = version("peft")
        lora_cfg = LoraConfig(
            task_type=TaskType.FEATURE_EXTRACTION,
            r=cfg.lora_rank,
            lora_alpha=cfg.lora_alpha,
            lora_dropout=cfg.lora_dropout,
            target_modules=["query", "key", "value"],
        )
        model[0].auto_model = get_peft_model(model[0].auto_model, lora_cfg)

    def eval_current() -> dict[str, float]:
        return evaluate_encoder_ir(
            lambda qs: model.encode(
                qs, batch_size=cfg.batch_size, normalize_embeddings=True, show_progress_bar=False
            ),
            lambda ps: model.encode(
                ps, batch_size=cfg.batch_size, normalize_embeddings=True, show_progress_bar=False
            ),
            val_rows,
            passage_texts,
            query_prefix=q_prefix,
            passage_prefix=p_prefix,
        )

    trainable = [parameter for parameter in model.parameters() if parameter.requires_grad]
    trainable_count = sum(parameter.numel() for parameter in trainable)
    optimizer = torch.optim.AdamW(trainable, lr=cfg.lr, weight_decay=cfg.weight_decay)
    total_steps = sum(map(len, epoch_batches))
    warmup_steps = min(round(total_steps * cfg.warmup_ratio), total_steps - 1)
    scheduler = get_linear_schedule_with_warmup(optimizer, warmup_steps, total_steps)
    loss_fn = losses.MultipleNegativesRankingLoss(model, scale=1.0 / cfg.temperature)
    best_dir = out / "best_model"
    best_score = (-1.0, -1.0)
    best_epoch = 0
    _LOG.info("검증 기준선 측정 시작 (%s개 문단, %s문항)", len(passage_texts), len(val_rows))
    before_metrics = eval_current()
    _LOG.info("검증 기준선 MRR@10 %.4f", before_metrics["mrr_at_10"])
    best_metrics = before_metrics
    best_adapter_state: dict = {}
    epoch_history: list[dict[str, Any]] = []

    for epoch, batches in enumerate(epoch_batches, start=1):
        model.train()
        total_loss = 0.0
        _LOG.info("학습 시작 %s/%s 에포크, %s개 배치", epoch, cfg.epochs, len(batches))
        for batch in batches:
            optimizer.zero_grad(set_to_none=True)
            features = []
            for column in ("anchor", "positive", "negative"):
                tokens = model.tokenize([row[column] for row in batch])
                features.append({key: value.to(device) for key, value in tokens.items()})
            loss = loss_fn(features, None)
            loss_value = float(loss.detach())
            if not math.isfinite(loss_value):
                raise RuntimeError(f"{epoch} 에포크에서 유한하지 않은 학습 손실을 확인했습니다.")
            total_loss += loss_value
            loss.backward()
            optimizer.step()
            scheduler.step()
        metrics = eval_current()
        epoch_history.append(
            {
                "epoch": epoch,
                "train_loss": total_loss / len(batches),
                "optimizer_steps": len(batches),
                **metrics,
            }
        )
        _LOG.info("검증 완료 %s/%s 에포크, MRR@10 %.4f", epoch, cfg.epochs, metrics["mrr_at_10"])
        key = (metrics["mrr_at_10"], metrics["hard_negative_win_rate"])
        if key > best_score:
            best_score = key
            best_epoch = epoch
            best_metrics = metrics
            if cfg.use_lora:
                best_adapter_state = {
                    name: value.detach().cpu().clone()
                    for name, value in get_peft_model_state_dict(model[0].auto_model).items()
                }
            else:
                model.save(str(best_dir))

    if cfg.use_lora:
        set_peft_model_state_dict(model[0].auto_model, best_adapter_state)
        model[0].auto_model = model[0].auto_model.merge_and_unload()
        model.save(str(best_dir))

    report = {
        "config": asdict(cfg),
        "device": device,
        "runtime": runtime,
        "query_prefix": q_prefix,
        "passage_prefix": p_prefix,
        "train_examples": len(train_rows),
        "train_triplets_expanded": len(triples),
        "trainable_parameters": trainable_count,
        "optimizer_steps": total_steps,
        "warmup_steps": warmup_steps,
        "validation_examples": len(val_rows),
        "corpus_passages": len(passage_texts),
        "before_metrics": before_metrics,
        "epoch_history": epoch_history,
        "best_epoch": best_epoch,
        "best_metrics": best_metrics,
        "best_checkpoint": str(best_dir),
        "onnx": {"requested": cfg.export_onnx, "exported": False},
    }
    report_path = out / "training_report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    if cfg.export_onnx:
        del model, trainable, loss_fn, optimizer, scheduler, features, loss
        _LOG.info("ONNX 내보내기 및 PyTorch 결과 대조 시작")
        best_loaded = SentenceTransformer(
            str(best_dir),
            device="cpu",
            local_files_only=True,
            model_kwargs={"attn_implementation": "eager", "use_safetensors": True},
        )
        report["onnx"].update(
            export_st_to_onnx(best_loaded, out / "onnx", max_seq_length=cfg.max_seq_length)
        )
        updated_report = report_path.with_suffix(".tmp")
        updated_report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        updated_report.replace(report_path)
    return report


def load_v2_corpus_and_splits(
    domain: str,
) -> tuple[list[TripletExample], list[TripletExample], dict[str, str]]:
    """Load hardware, interior, or combined v2 triplet splits and their passage dictionaries."""
    train_root = REPO_ROOT / "data" / "rag" / "training"
    passages: dict[str, str] = {}
    train_rows: list[TripletExample] = []
    val_rows: list[TripletExample] = []

    if domain in {"hardware", "combined"}:
        from app.domains.hardware.pc_consultation.reviewed_documents import manufacturer_points
        from app.domains.hardware.rag_sources import load_extended_hardware_points
        from app.rag.loader import load_corpus
        from app.rag.points import build_points

        hw_points = [
            *build_points(load_corpus()),
            *manufacturer_points(),
            *load_extended_hardware_points(),
        ]
        passages.update(
            (p.payload["chunk_key"], p.payload["chunk_text"])
            for p in hw_points
            if p.payload["verification_status"] == "verified"
        )
        hw_dir = train_root / "hardware_finetune_v2"
        train_rows.extend(read_triplets(hw_dir / "train.jsonl"))
        val_rows.extend(read_triplets(hw_dir / "validation.jsonl"))

    if domain in {"interior", "combined"}:
        from app.domains.interior.consultation.retrieval import (
            _CONSULTATION,
            _SOURCE_CHECKED,
            DEFAULT_CARDS,
            DEFAULT_EXPANDED,
            DEFAULT_SUPPLEMENT,
            _load_points,
        )

        int_points = _load_points(DEFAULT_CARDS, DEFAULT_SUPPLEMENT, DEFAULT_EXPANDED)
        passages.update(
            (p.payload["chunk_key"], p.payload["chunk_text"])
            for p in int_points
            if p.payload["verification_status"] == _SOURCE_CHECKED
            and _CONSULTATION in p.payload["categories"]
        )
        int_dir = train_root / "interior_finetune_v2"
        train_rows.extend(read_triplets(int_dir / "train.jsonl"))
        val_rows.extend(read_triplets(int_dir / "validation.jsonl"))

    if not train_rows or not val_rows:
        raise ValueError(f"지원하는 도메인(hardware, interior, combined)을 확인해 주세요: {domain}")
    return train_rows, val_rows, passages


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--domain", choices=("hardware", "interior", "combined"), default="combined"
    )
    parser.add_argument("--base-model", default="intfloat/multilingual-e5-large")
    parser.add_argument("--revision", help="고정 Hugging Face 모델 커밋 SHA")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--max-seq-length", type=int, default=256)
    parser.add_argument("--use-lora", action="store_true")
    parser.add_argument("--no-onnx", action="store_true")
    parser.add_argument("--local-files-only", action="store_true")
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "backend" / ".cache" / "st-finetune-v2",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    train_rows, val_rows, passages = load_v2_corpus_and_splits(args.domain)
    cfg = STFinetuneConfig(
        base_model=args.base_model,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        max_seq_length=args.max_seq_length,
        use_lora=args.use_lora,
        export_onnx=not args.no_onnx,
        revision=args.revision,
        local_files_only=args.local_files_only,
    )
    report = run_sentence_transformer_finetune(
        train_rows, val_rows, passages, args.output, config=cfg
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
