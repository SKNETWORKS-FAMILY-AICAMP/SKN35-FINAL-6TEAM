"""동일한 미공개 입력으로 V1과 사용자가 정한 최종 PC 어댑터를 비교한다."""

import argparse
import hashlib
import json
import os
from collections import Counter
from http.client import HTTPException
from pathlib import Path
from unittest.mock import patch

from app.core.config import REPO_ROOT
from app.domains.hardware.pc_consultation import advisor, intent
from prepare_v2 import InputIndex
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from run import DATA, INTENTS, PROMPTS, check, dumps, score, unique_fields, valid
from serve_intent import DATASETS

BANK = Path(__file__).with_name("blind.jsonl")
OUTPUT = DATA.parent / "demo"
REPORTS = REPO_ROOT / "docs/김경민/파인튜닝데이터/상담평가/PC"
RUN = TypeAdapter(intent.Identity)


def write_report(run, filename, text):
    """공유할 Markdown만 저장하고 예측과 호출 기록은 로컬에 둔다."""
    path = REPORTS / RUN.validate_python(run) / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf8", newline="\n") as file:
        file.write(text)
    return path


class Worker(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: intent.Identity
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    adapter_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def identify(expected):
    try:
        raw = intent._worker({"task": "identity"}, timeout=10, limit=2048)
        worker = Worker.model_validate(json.loads(raw, object_pairs_hook=unique_fields))
    except (OSError, HTTPException, KeyError, ValueError, TypeError, RecursionError):
        raise ValueError("로컬 PC 서버와 버전 확인 기능을 확인하세요.") from None
    if worker.model != expected:
        raise ValueError("요청한 실행명과 실제 워커가 다릅니다.")
    return worker


def local_env(run):
    return {
        "BUILDWISE_PC_PROVIDER": intent.LOCAL,
        "BUILDWISE_PC_EXPECTED_RUN": RUN.validate_python(run),
        "BUILDWISE_RECORDER": "off",
        "HF_HUB_OFFLINE": "1",
        "OPENAI_API_KEY": "",
    }


def plan_output(turns):
    *previous, question = turns
    history = [
        {"role": "assistant" if i % 2 else "user", "content": text}
        for i, text in enumerate(previous)
    ]
    hint = intent.predict(question, history)
    if not hint or not hint.plan:
        raise advisor.AdvisorError("의도 모델 응답 누락")
    return hint.plan.model_dump(exclude_none=True)


def bank():
    rows = []
    groups = set()
    for line in BANK.read_text("utf8").splitlines():
        row = json.loads(line, object_pairs_hook=unique_fields)
        turns = row["turns"]
        if (
            not row["group"]
            or row["group"] in groups
            or not isinstance(turns, list)
            or len(turns) not in (1, 3, 5)
            or any(
                not isinstance(t, str)
                or not t.strip()
                or len(t) > 750
                or "<|" in t
                or "|>" in t
                for t in turns
            )
            or not valid(row["target"], "plan")
        ):
            raise ValueError("평가 문항 형식 또는 식별자 오류")
        intent.Plan.model_validate(row["target"])
        groups.add(row["group"])
        rows.append({**row, "task": "plan"})
    counts = Counter(row["target"]["intent"] for row in rows)
    if counts.keys() != INTENTS or len(set(counts.values())) != 1:
        raise ValueError("의도별 문항 수가 같아야 합니다.")
    return rows


def audit(rows, references):
    index = InputIndex()
    for reference in references:
        index.insert(reference, reference=True, held_out=True)
    for row in rows:
        if not index.insert(row, held_out=True):
            raise ValueError(f"기존 문항과 중복 또는 유사한 입력 {row['group']}")


def reference_rows(folders):
    for folder in folders:
        info = json.loads((folder / "manifest.json").read_text("utf8"))
        if info.get("dataset", "intent-v1") != folder.name:
            raise ValueError("대조 폴더와 학습 데이터 버전이 다릅니다.")
        for split in check(folder).values():
            yield from split


def fingerprint(rows):
    data = json.dumps([PROMPTS["plan"], rows], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def measure(rows, run):
    worker = identify(run)
    predictions = {}
    for row in rows:
        try:
            predictions[row["group"]] = plan_output(row["turns"])
        except advisor.AdvisorError:
            # 서버 중단이나 교체 시 측정값을 버린다. 개별 출력 오류는 오답으로 남긴다.
            if identify(run) != worker:
                raise ValueError("측정 중 워커가 변경됐습니다.") from None
            predictions[row["group"]] = None
    if identify(run) != worker or not any(predictions.values()):
        raise ValueError("유효한 측정이 없거나 측정 중 워커가 변경됐습니다.")
    return {
        "worker": worker.model_dump(),
        "suite": fingerprint(rows),
        "predictions": predictions,
    }


def metrics(rows, record, expected):
    worker = Worker.model_validate(record["worker"])
    outputs = record["predictions"]
    if (
        worker.model != expected
        or record["suite"] != fingerprint(rows)
        or set(outputs) != {r["group"] for r in rows}
        or not any(outputs.values())
    ):
        raise ValueError("실행명, 문항 또는 측정 결과가 맞지 않습니다.")
    for pred in outputs.values():
        if pred is not None:
            intent.Plan.model_validate(pred)
    return score(rows, [dumps(outputs[r["group"]]) for r in rows])


def comparison(rows, baseline, final, first, last):
    if not first.startswith("v1/") or last.startswith("v1/"):
        raise ValueError("첫 번째는 V1, 두 번째는 최종 모델을 지정하세요.")
    a, b = metrics(rows, baseline, first), metrics(rows, final, last)
    if baseline["worker"]["revision"] != final["worker"]["revision"]:
        raise ValueError("기본 모델 리비전이 다릅니다.")
    if baseline["worker"]["adapter_sha256"] == final["worker"]["adapter_sha256"]:
        raise ValueError("동일한 어댑터입니다.")

    def hits(record):
        return {
            r["group"] for r in rows if record["predictions"][r["group"]] == r["target"]
        }

    before, after = hits(baseline), hits(final)
    lines = [
        "# PC 구매 상담 의도 모델 비교",
        "",
        (
            f"V1 `{first}`과 최종 `{last}`에 같은 가상 상담 {len(rows)}건을 입력했다. "
            "개별 응답 오류도 분모에 포함했다. 실제 상품 추천·견적 품질은 별도 평가한다."
        ),
        "",
        "| 항목 | V1 | 최종 | 변화 |",
        "|---|---:|---:|---:|",
    ]
    for field, label in (
        ("exact_match", "전체 조건 일치율"),
        ("accuracy", "의도 정확도"),
        ("macro_f1", "의도별 평균 F1"),
        ("valid", "출력 형식 통과율"),
    ):
        lines.append(
            f"| {label} | {a[field]:.1%} | {b[field]:.1%} | {(b[field] - a[field]) * 100:+.1f}%p |"
        )
    lines += [
        "",
        (
            f"전체 조건이 일치한 문항은 {len(before)}건에서 {len(after)}건으로 바뀌었다. "
            f"새로 맞힌 문항은 {len(after - before)}건, 새로 틀린 문항은 {len(before - after)}건이다."
        ),
        "",
        "## 의도별 분류 정답 수",
        "",
        "| 의도 | V1 | 최종 |",
        "|---|---:|---:|",
    ]
    for key, (n, total) in a["per_intent"].items():
        lines.append(f"| {key} | {n}/{total} | {b['per_intent'][key][0]}/{total} |")
    lines += [
        "",
        "## 전체 조건 일치 여부가 바뀐 문항",
        "",
        "개선 문항 " + (", ".join(sorted(after - before)) or "없음"),
        "",
        "회귀 문항 " + (", ".join(sorted(before - after)) or "없음"),
        "",
        f"문항·지침 지문 `{baseline['suite'][:12]}` · 기본 모델 `{baseline['worker']['revision'][:12]}`",
        "",
        f"어댑터 지문 V1 `{baseline['worker']['adapter_sha256'][:12]}` · 최종 `{final['worker']['adapter_sha256'][:12]}`",
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", action="store_true")
    mode.add_argument("--measure", metavar="버전/실행명")
    mode.add_argument("--compare", nargs=2, metavar=("V1", "최종"))
    args = parser.parse_args()
    rows = bank()
    if args.audit:
        folders = [DATA.with_name(f"intent-{v}") for v in DATASETS]
        folders = [folder for folder in folders if folder.is_dir()]
        if not folders:
            raise ValueError("대조할 학습 데이터가 없습니다.")
        audit(rows, reference_rows(folders))
        print("대조 완료", [p.name for p in folders], len(rows), fingerprint(rows)[:12])
        return
    if args.measure:
        with patch.dict(os.environ, local_env(args.measure)):
            path = OUTPUT / args.measure / "blind.json"
            if path.exists():
                raise FileExistsError(path)
            folder = DATA.with_name("intent-" + args.measure.split("/")[0])
            audit(rows, reference_rows([folder]))
            result = measure(rows, args.measure)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf8") as file:
                file.write(dumps(result) + "\n")
            print(path, "개별 오류", list(result["predictions"].values()).count(None))
        return
    first, last = map(RUN.validate_python, args.compare)
    records = [
        json.loads(
            (OUTPUT / run / "blind.json").read_text("utf8"),
            object_pairs_hook=unique_fields,
        )
        for run in (first, last)
    ]
    report = comparison(rows, *records, first, last)
    print(write_report(last, "v1-final.md", report))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(str(exc)) from None
