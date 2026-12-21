"""저장소 루트에서 실행해 학습 기록과 해시를 모은다. Python 3.11 이상."""

import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

SFT = Path("var/buildwise-interior/llama-sft")
PC = Path("var/buildwise-pc/intent-v1")
RAG = Path("backend/.cache/rag-evaluations")
files = {}
missing = []
errors = {}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect_file(path, fields=""):
    key = path.as_posix()
    if not path.is_file():
        missing.append(key)
        return
    try:
        entry = files[key] = {"sha256": digest(path)}
        if fields:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            entry["values"] = {k: data[k] for k in fields.split() if k in data}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        errors[key] = type(exc).__name__


def inspect_data(folder):
    for name in ("train.jsonl", "heldout.jsonl", "token_audit.json"):
        inspect_file(folder / name)
    if folder == SFT:
        inspect_file(folder / "validation.jsonl")
        inspect_file(folder / "audit.json", "candidates retained exclusions files")
    else:
        inspect_file(folder / "criteria.jsonl")
        inspect_file(folder / "external_holdout.json")
        inspect_file(
            folder / "selection.json",
            "candidates prior new_candidates synthetic source_counts files",
        )
        inspect_file(
            folder / "screening.json",
            "total retained target_sources sources source_counts train_sha train_file counts",
        )
    # 원문과 답변은 내보내지 않고, 실제 길이 검사를 통과한 행만 집계한다.
    try:
        audit = json.loads((folder / "token_audit.json").read_text(encoding="utf-8-sig"))
        used = Counter(audit["trained_candidate_ids"])
        counts = Counter()
        selected = []
        with (folder / "train.jsonl").open(encoding="utf-8-sig") as stream:
            for line in stream:
                row = json.loads(line)
                identifier = row["id"]
                if used[identifier] > 0:
                    used[identifier] -= 1
                    target = row.get(
                        "target_source", "seller_original" if folder == SFT else "unknown"
                    )
                    source = f"{row['source']}/{target}"
                    counts[source] += 1
                    selected.append([hashlib.sha256(identifier.encode()).hexdigest(), source])
        files[(folder / "token_audit.json").as_posix()].update(
            selected_by_source=counts,
            unmatched_ids=sum(used.values()),
            id_sha256_and_source=selected,
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        errors[folder.as_posix()] = type(exc).__name__


def inspect_run(folder):
    inspect_file(
        folder / "run.json",
        "base_model quantized_model revision epoch train_rows intent_data input_sha256",
    )
    inspect_file(folder / "complete.json", "step total utc loss adapter_sha256")
    inspect_file(folder / "adapter/adapter_model.safetensors")
    inspect_file(folder / "metrics.jsonl")


def main():
    if not Path("backend/app/rag").is_dir() or not Path("scripts/rag_ml").is_dir():
        raise SystemExit("SKN35-FINAL-6TEAM 최상위 폴더에서 실행하세요.")
    for name in ("epoch1", "intent-v2", "followup-v3"):
        if not (SFT / name / "run.json").is_file():
            missing.append((SFT / name / "run.json").as_posix())
    for run in sorted(SFT.glob("*/run.json")):
        inspect_run(run.parent)
    for data in sorted(
        {SFT, SFT / "intent-data-v2", SFT / "followup-data-v3"}
        | {p.parent for p in SFT.glob("*/token_audit.json")}
    ):
        inspect_data(data)
    if PC.is_dir():
        inspect_file(PC / "manifest.json", "archive_sha256 counts files")
        for name in ("train.jsonl", "validation.jsonl", "test.jsonl"):
            inspect_file(PC / name)
    for run in sorted(PC.glob("runs/*/run.json")):
        inspect_run(run.parent)
    for prefix in ("dual-adapter-", "domain-dpr-", "korquad-epoch-"):
        logs = sorted(RAG.glob(prefix + "*/training.json"))
        if not logs:
            missing.append(f"{RAG.as_posix()}/{prefix}*/training.json")
        for log in logs:
            inspect_file(
                log,
                "seed model revision files_sha256 folds trials chosen full_fit_questions "
                "passages sources losses checkpoint_sha256 runs train_sha256 dev_sha256 "
                "questions_trained dpr_losses mlm_losses",
            )
            for checkpoint in log.parent.glob("*.npz"):
                inspect_file(checkpoint)
    if not files:
        raise SystemExit("학습 기록을 찾지 못했습니다. 학습에 사용한 저장소와 폴더를 확인하세요.")
    out = Path("var") / f"training-audit-{datetime.now():%Y%m%d-%H%M%S-%f}.json"
    out.parent.mkdir(exist_ok=True)
    with out.open("x", encoding="utf-8") as stream:
        json.dump(
            dict(files=files, missing=missing, errors=errors), stream, ensure_ascii=False, indent=2
        )
    print(f"가져올 파일 {out.resolve()}")
    print(f"확인한 파일 {len(files)}개 / 누락 {len(missing)}개 / 읽기 오류 {len(errors)}개")


if __name__ == "__main__":
    main()
