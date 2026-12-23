"""Check a running PC worker against authored development cases and reviewed RAG keys."""

import argparse
import json
import os
from collections import Counter
from time import monotonic
from unittest.mock import patch

from app.core.config import REPO_ROOT
from blind import advisor, identify, local_env, plan_output
from run import EXTRA_VALIDATIONS, NEW_VALIDATION, V5_VALIDATION, dumps, score
from validation_v2 import validation_plans
from validation_v4 import development as development_v4
from validation_v5 import development as development_v5


def evaluate_plans(rows):
    outputs = []
    mismatches = []
    failures = 0
    start = monotonic()
    for row in rows:
        try:
            plan = plan_output(row["turns"])
            outputs.append(dumps(plan))
            if plan != row["target"]:
                mismatches.append(row["group"])
        except advisor.AdvisorError:
            failures += 1
            outputs.append("")
            mismatches.append(row["group"])
    return {
        "metrics": score(rows, outputs),
        "failures": failures,
        "mismatches": mismatches,
        "seconds": round(monotonic() - start, 2),
    }


def evaluate_retrieval(rows):
    counts = Counter(
        failures=0, answerable=0, insufficient=0, retrieved=0, cited=0, no_citation=0
    )
    misses = []
    start = monotonic()
    retrieve = advisor._retrieve

    def observed(query, context):
        mode, sources = retrieve(query, context)
        found.update(s["chunk_key"] for s in sources)
        return mode, sources

    with patch.object(advisor, "_retrieve", observed):
        for row in rows:
            found = set()
            gold = set(row["gold"])
            counts["answerable" if gold else "insufficient"] += 1
            try:
                reply = advisor.advise(row["question"], {}, [])
            except advisor.AdvisorError:
                counts["failures"] += 1
                reply = None
            cited = {s["chunk_key"] for s in reply["sources"]} if reply else set()
            if gold:
                counts["retrieved"] += bool(gold & found)
                counts["cited"] += bool(gold & cited)
                matched = bool(gold & found & cited)
            else:
                matched = bool(reply and not cited)
                counts["no_citation"] += matched
            if not matched:
                misses.append(row.get("id", row["question"]))
    return dict(**counts, misses=misses, seconds=round(monotonic() - start, 2))


def development_sets(dataset):
    yield "validation", list(validation_plans())
    # 기존 평가에서 사용하던 공통 문항과 V4 신규 문항을 이전 모델에도 유지한다.
    sources = {NEW_VALIDATION: development_v4, V5_VALIDATION: development_v5}
    for split in EXTRA_VALIDATIONS.get(f"intent-{dataset}", (NEW_VALIDATION,)):
        yield split, [r for r in sources[split]() if r["task"] == "plan"]


def reports(worker, *, retrieval):
    for name, rows in development_sets(worker.model.split("/")[0]):
        report = evaluate_plans(rows)
        if identify(worker.model) != worker:
            raise ValueError("검증 중 워커가 변경됐습니다.")
        yield dict(run=worker.model, split=name, **report)
    if retrieval:
        points, encoder, _ = advisor._start_index()[1].result()
        path = REPO_ROOT / "data/rag/evaluation/consultation_40.jsonl"
        rows = [json.loads(line) for line in path.read_text("utf8").splitlines()]
        if not points or not rows or len({r["id"] for r in rows}) != len(rows):
            raise ValueError("검색 자료 또는 평가 문항을 확인하세요.")
        results = evaluate_retrieval(rows)
        if identify(worker.model) != worker:
            raise ValueError("검색 검수 중 워커가 변경됐습니다.")
        yield {
            "run": worker.model,
            "documents": len(points),
            "dense": encoder is not None,
            "retrieval": results,
            "failures": results["failures"],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-run", required=True, help="서버의 버전/실행명")
    parser.add_argument(
        "--retrieval", action="store_true", help="검색·인용 검증 40건도 실행"
    )
    args = parser.parse_args()
    failed = 0
    with (
        patch.dict(os.environ, local_env(args.expected_run)),
        patch.object(
            advisor,
            "_request_openai",
            side_effect=AssertionError("외부 생성 호출 금지"),
        ),
    ):
        worker = identify(args.expected_run)
        for report in reports(worker, retrieval=args.retrieval):
            print(dumps(report), flush=True)
            failed += report["failures"]
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
