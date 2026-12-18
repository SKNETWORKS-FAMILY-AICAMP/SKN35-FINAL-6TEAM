"""기존 평가 질문과 채점 근거를 보존하고, 조건 대조쌍의 첫 발화를 분리한다."""

import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
RAG = ROOT / "data/rag"
sys.path.insert(0, str(HERE.parent))
from 평가_실행 import question_key

MODES = ("off", "keyword", "base", "tuned", "hybrid")
MODEL = "gpt-5.4-nano"


def read(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def dump(row):
    return json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"


def examples(source):
    for line, row in enumerate(read(RAG / source), 1):
        if "variants" in row:
            for variant, item in enumerate(row["variants"], 1):
                turns = (
                    [row["scenario"], item["detail"]]
                    if item["detail"]
                    else [row["scenario"]]
                )
                yield f"condition-{line:02}-{variant}", line, turns, item
        else:
            yield (
                row.get("id", f"holdout-{line:02}"),
                line,
                row.get("turns") or [row["question"]],
                row,
            )


def build():
    for name in (
        "evaluation/consultation_40",
        "evaluation/contrast_20",
        "interior/bge_m3_holdout",
        "interior/bge_conditions/test",
        "interior/consultation_final_eval",
    ):
        source = name + ".jsonl"
        domain = "pc" if name.startswith("evaluation/") else "interior"
        for key, line, turns, row in examples(source):
            yield {
                "id": key,
                "domain": domain,
                "source": source,
                "line": line,
                "turns": turns,
                "gold": row["gold"],
                "group": row.get("type", row.get("group", name.split("/")[-1])),
                "expected": row.get("expected_behavior") or row.get("needs"),
                "foil": row.get("foil") or row.get("negative"),
            }


def validate(rows):
    if Counter(r["domain"] for r in rows) != {"pc": 60, "interior": 57}:
        raise ValueError("평가셋 수량 변경")
    keys = [question_key(" ".join(r["turns"])) for r in rows]
    if len(set(keys)) != len(rows) or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("중복 평가 질문 또는 번호")
    training = set()
    sources = [
        *sorted((RAG / "training").glob("**/*train*.jsonl")),
        RAG / "training/consultation_pilot.jsonl",
        RAG / "interior/consultation_train.jsonl",
        RAG / "interior/bge_conditions/train.jsonl",
    ]
    for path in sources:
        for _, _, turns, _ in examples(str(path.relative_to(RAG))):
            training.add(question_key(" ".join(turns)))
    matches = [r["id"] for key, r in zip(keys, rows, strict=True) if key in training]
    if matches:
        raise ValueError(f"학습 질문과 동일한 문항 {matches}")
    if rows != list(build()):
        raise ValueError("질문·정답이 기존 평가 자료와 다릅니다.")


if __name__ == "__main__":
    cases = list(build())
    validate(cases)
    (HERE / "cases.jsonl").write_text("".join(map(dump, cases)), encoding="utf-8")
    print(Counter((r["domain"], bool(r["gold"]), len(r["turns"])) for r in cases))
