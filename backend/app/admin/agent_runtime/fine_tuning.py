"""파인튜닝 전 자료 검사·JSONL 준비. RunPod/API 호출이나 학습 실행은 없다."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .engine import RuntimeErrorCode

SCHEMA_VERSION = 2


def _normalized(text: str) -> str:
    return " ".join(re.findall(r"[가-힣A-Za-z0-9]+", text.casefold()))


def manifest_digest(directory: str | Path) -> str:
    """검수 기록(사람 검수표)에 따로 적어 둘 manifest 지문. 실행 때 이 값과 대조한다."""
    return hashlib.sha256((Path(directory) / "review_manifest.json").read_bytes()).hexdigest()


@dataclass(frozen=True)
class ReviewedPair:
    source_id: str
    group_id: str
    instruction: str
    response: str
    human_approved: bool
    rights_cleared: bool
    pii_redacted: bool
    synthetic: bool = False


def validate_pairs(train: list[ReviewedPair], holdout: list[ReviewedPair]) -> None:
    if not train or not holdout:
        raise RuntimeErrorCode("학습과 독립 평가 자료가 모두 필요합니다.")
    seen = set()
    texts: dict[str, str] = {}
    for split, pairs in (("train", train), ("holdout", holdout)):
        for pair in pairs:
            key = _normalized(pair.instruction) + "\n" + _normalized(pair.response)
            if key in texts:
                raise RuntimeErrorCode("같은 지시·응답이 두 번 들어 있습니다(누출·중복).")
            texts[key] = split
    for pair in [*train, *holdout]:
        if (
            not pair.human_approved
            or not pair.rights_cleared
            or not pair.pii_redacted
            or pair.synthetic
            or not pair.source_id
            or not pair.group_id
            or not pair.instruction.strip()
            or not pair.response.strip()
        ):
            raise RuntimeErrorCode("파인튜닝 자료의 승인·권리·비식별·필드 검사가 실패했습니다.")
        if pair.source_id in seen:
            raise RuntimeErrorCode("원본 ID가 중복됩니다.")
        seen.add(pair.source_id)
    if {p.group_id for p in train} & {p.group_id for p in holdout}:
        raise RuntimeErrorCode("학습·평가 그룹이 겹칩니다.")


def prepare_jsonl(
    train: list[ReviewedPair],
    holdout: list[ReviewedPair],
    output_dir: str | Path,
    *,
    approved_by: str,
) -> tuple[Path, Path]:
    """명시적으로 호출할 때만 로컬 파일을 만든다. 모델 제공자에 전송하지 않는다.

    manifest만으로는 파일과 manifest를 함께 바꾼 경우를 못 막는다. 그래서 만든 뒤
    ``manifest_digest()`` 값을 사람 검수 기록에 적고, 학습 실행 때
    ``run_lora --expect-manifest-sha256``으로 대조한다.
    """
    if not approved_by.strip():
        raise RuntimeErrorCode("자료를 승인한 사람(approved_by)이 필요합니다.")
    validate_pairs(train, holdout)
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    paths = (directory / "train.jsonl", directory / "holdout.jsonl")
    for path, examples in zip(paths, (train, holdout), strict=True):
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            for pair in examples:
                stream.write(
                    json.dumps(
                        {
                            "messages": [
                                {"role": "user", "content": pair.instruction},
                                {"role": "assistant", "content": pair.response},
                            ],
                            "source_id": pair.source_id,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "approval_basis": "human_approved, rights_cleared, pii_redacted",
        "approved_by": approved_by.strip(),
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "train_count": len(train),
        "holdout_count": len(holdout),
        "train_sha256": hashlib.sha256(paths[0].read_bytes()).hexdigest(),
        "holdout_sha256": hashlib.sha256(paths[1].read_bytes()).hexdigest(),
    }
    (directory / "review_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return paths
