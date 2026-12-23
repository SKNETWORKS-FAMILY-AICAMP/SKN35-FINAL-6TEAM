"""RunPod 안에서 수동 실행할 LoRA 학습 진입점. 기본은 계획 검증만 한다.

사용 전: 사람 검수 자료 JSONL/manifest, 권리 확인된 로컬 모델, Claude 코드 검수.
`--execute` 없이는 torch·datasets·TRL을 가져오거나 GPU를 사용하지 않는다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from .engine import RuntimeErrorCode
from .fine_tuning import _normalized

SCHEMA_VERSION = 2


def _check_rows(name: str, lines: list[dict]) -> tuple[set[str], set[str]]:
    ids: set[str] = set()
    texts: set[str] = set()
    for row in lines:
        messages = row.get("messages")
        source_id = row.get("source_id")
        if (
            not isinstance(source_id, str)
            or not source_id
            or source_id in ids
            or not isinstance(messages, list)
            or len(messages) != 2
            or [m.get("role") if isinstance(m, dict) else None for m in messages]
            != ["user", "assistant"]
            or any(
                not isinstance(m.get("content"), str) or not m["content"].strip() for m in messages
            )
        ):
            raise RuntimeErrorCode(f"{name} 행 형식이 올바르지 않습니다(user→assistant 한 쌍).")
        ids.add(source_id)
        texts.add("\n".join(_normalized(m["content"]) for m in messages))
    return ids, texts


def validate_training_files(
    data_dir: str | Path, *, expect_manifest_sha256: str | None = None
) -> dict:
    return _load_verified(data_dir, expect_manifest_sha256)[0]


def _load_verified(
    data_dir: str | Path, expect_manifest_sha256: str | None
) -> tuple[dict, dict[str, list[dict]]]:
    """한 번 읽은 바이트로 검사하고, 학습에도 그 내용만 쓴다(검사 뒤 파일 바꿔치기 방지)."""
    directory = Path(data_dir)
    manifest_path = directory / "review_manifest.json"
    if not manifest_path.is_file():
        raise RuntimeErrorCode("사람 검수 manifest가 없습니다.")
    raw_manifest = manifest_path.read_bytes()
    if (
        expect_manifest_sha256 is not None
        and hashlib.sha256(raw_manifest).hexdigest() != expect_manifest_sha256.strip().lower()
    ):
        raise RuntimeErrorCode("manifest가 사람 검수 기록의 지문과 다릅니다.")
    manifest = json.loads(raw_manifest.decode("utf-8"))
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise RuntimeErrorCode("검수 manifest 버전이 맞지 않습니다. 자료를 다시 준비하세요.")
    if not str(manifest.get("approved_by", "")).strip():
        raise RuntimeErrorCode("manifest에 승인자가 없습니다.")
    result = {}
    verified: dict[str, list[dict]] = {}
    seen: list[tuple[set[str], set[str]]] = []
    for name, count_key, hash_key in (
        ("train.jsonl", "train_count", "train_sha256"),
        ("holdout.jsonl", "holdout_count", "holdout_sha256"),
    ):
        path = directory / name
        if not path.is_file():
            raise RuntimeErrorCode(f"{name} 파일이 없습니다.")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest.get(hash_key):
            raise RuntimeErrorCode(f"{name} 검수 이후 내용이 바뀌었습니다.")
        try:
            lines = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line]
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeErrorCode(f"{name}을 읽지 못했습니다.") from exc
        if not lines or len(lines) != manifest.get(count_key):
            raise RuntimeErrorCode(f"{name} 건수가 검수 기록과 다릅니다.")
        seen.append(_check_rows(name, lines))
        result[name] = len(lines)
        verified[name] = [{"messages": row["messages"]} for row in lines]
    (train_ids, train_texts), (holdout_ids, holdout_texts) = seen
    if train_ids & holdout_ids or train_texts & holdout_texts:
        raise RuntimeErrorCode("학습·평가 자료가 겹칩니다.")
    result["approved_by"] = manifest["approved_by"]
    return result, verified


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="검수 자료 기반 로컬 LoRA 학습")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--model-dir", required=True, help="권리 확인된 로컬 기본 모델 경로")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--execute", action="store_true", help="검수 뒤 명시적으로 학습 실행")
    parser.add_argument(
        "--expect-manifest-sha256",
        help="사람 검수 기록에 적힌 manifest 지문. --execute에는 필수",
    )
    parser.add_argument("--max-steps", type=int, default=200, help="비용 상한용 최대 학습 단계")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    if args.execute and not args.expect_manifest_sha256:
        raise RuntimeErrorCode("--execute에는 --expect-manifest-sha256이 필요합니다.")
    if not 1 <= args.max_steps <= 5000:
        raise RuntimeErrorCode("--max-steps는 1~5000이어야 합니다.")
    counts, verified = _load_verified(args.data_dir, args.expect_manifest_sha256)
    model_dir = Path(args.model_dir)
    if not (model_dir / "config.json").is_file():
        raise RuntimeErrorCode("로컬 기본 모델 폴더(config.json)가 없습니다.")
    output_dir = Path(args.output_dir).resolve()
    data_dir = Path(args.data_dir).resolve()
    if output_dir == data_dir or output_dir.is_relative_to(data_dir):
        raise RuntimeErrorCode("결과 폴더를 학습 자료 폴더 밖에 두세요.")
    if not args.execute:
        print(json.dumps({"status": "PLAN_ONLY", "counts": counts}, ensure_ascii=False))
        return 0

    # 실행 중 모델·자료를 인터넷에서 내려받거나 올리지 않게 막는다.
    # 미리 0이 들어 있어도 덮어쓴다(setdefault로는 막지 못함).
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_DATASETS_OFFLINE"] = "1"

    # 아래 선택형 패키지는 RunPod 실행 환경에 설치한다. import 시점에는 비용이 들지 않는다.
    from datasets import Dataset
    from peft import LoraConfig
    from trl import SFTConfig, SFTTrainer

    train = Dataset.from_list(verified["train.jsonl"])
    holdout = Dataset.from_list(verified["holdout.jsonl"])
    config = SFTConfig(
        output_dir=str(output_dir),
        max_length=1024,
        per_device_train_batch_size=1,
        gradient_accumulation_steps=4,
        num_train_epochs=1,
        max_steps=args.max_steps,
        seed=args.seed,
        learning_rate=2e-4,
        eval_strategy="epoch",
        save_strategy="epoch",
        report_to="none",
        push_to_hub=False,
    )
    trainer = SFTTrainer(
        model=str(model_dir),
        args=config,
        train_dataset=train,
        eval_dataset=holdout,
        peft_config=LoraConfig(
            task_type="CAUSAL_LM",
            r=8,
            lora_alpha=16,
            lora_dropout=0.05,
            target_modules="all-linear",
        ),
    )
    trainer.train()
    metrics = trainer.evaluate()
    trainer.save_model(str(output_dir / "adapter"))
    (output_dir / "eval_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
