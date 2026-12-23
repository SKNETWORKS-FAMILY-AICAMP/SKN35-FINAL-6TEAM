"""Run a local top-five retrieval evaluation independently of pytest."""

import argparse
import json
import os
import subprocess
import sys
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from time import perf_counter

HERE = Path(__file__).resolve().parent
TESTS = HERE.parents[1]
sys.path[:0] = [str(HERE.parents[2]), str(HERE.parents[1])]

from tests.common.runtime import get_test_python, validate_python_runtime  # noqa: E402
from tests.rag_agent.evaluation.metrics import load_cases, score, summarize  # noqa: E402
from tests.rag_agent.evaluation.retrieval import open_search  # noqa: E402


def evaluate(domain, cases, cards):
    with ExitStack() as stack:
        try:
            available, search = stack.enter_context(open_search(domain, cards))
            if not available:
                raise ValueError("empty corpus")
        except Exception as exc:
            print(f"{domain}: {exc}", file=sys.stderr)
            for case in cases:
                yield (
                    case
                    | {"mode": "-", "ms": None}
                    | score(case, [], set(), f"검색 준비 실패 ({type(exc).__name__})")
                )
            return
        for case in cases:
            start = perf_counter()
            try:
                mode, keys = search(case["question"])
            except Exception as exc:
                print(f"{case['id']}: {exc}", file=sys.stderr)
                yield (
                    case
                    | {"mode": "-", "ms": None}
                    | score(case, [], available, f"검색 오류 ({type(exc).__name__})")
                )
                continue
            ms = round((perf_counter() - start) * 1000, 3)
            if domain == "interior" and cards:
                mode = "cards-keyword"
            yield case | {"mode": mode, "ms": ms} | score(case, keys, available)


def report_root(path):
    root = Path(path).resolve()
    if not root.is_relative_to(TESTS):
        raise argparse.ArgumentTypeError("결과는 backend/tests 내부에만 저장할 수 있습니다.")
    return root


def read_history(path):
    history = {}
    for row in json.loads(path.read_text(encoding="utf-8"))["cases"]:
        key = row["id"]
        if key in history:
            raise ValueError(f"중복 기록: {key}")
        history[key] = row
    return history


def replay(case, history):
    old = history.get(case["id"])
    missing = case | {"mode": "replay", "ms": None}
    if not old:
        return missing | score(case, [], set(), "검색 기록 없음")
    if any(old[k] != case[k] for k in ("domain", "question", "type", "gold")):
        return missing | score(case, [], set(), "질문 또는 기대 문단 변경 · 다시 검색 필요")
    keys = old["top5"]
    if (
        not isinstance(keys, list)
        or len(keys) > 5
        or not all(isinstance(k, str) and k.strip() for k in keys)
    ):
        raise ValueError(f"{case['id']} 검색 순위 형식 오류")
    # Earlier reports stored the corpus eligibility check as Blocked, not a corpus snapshot.
    error = (old["reason"] or "기존 검색 불가") if old["status"] == "Blocked" else ""
    mode = old["mode"].removeprefix("replay/")
    return (
        case
        | {"mode": f"replay/{mode}", "ms": old["ms"]}
        | score(case, keys, set(case["gold"]), error)
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--domain", choices=["pc", "interior", "all"], default="all")
    parser.add_argument("--type", choices=["normal", "exception", "all"], default="all")
    parser.add_argument(
        "--interior-cards", action="store_true", help="인테리어 로컬 카드 키워드 검색"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--validate-only", action="store_true")
    group.add_argument("--replay", type=Path, help="기존 results.json으로 재채점")
    parser.add_argument("--output", type=report_root, default=str(TESTS / "reports" / "rag"))
    args = parser.parse_args()
    if args.interior_cards and args.replay:
        parser.error("재채점 시 검색 방식을 변경할 수 없습니다.")
    history = read_history(args.replay) if args.replay else None
    if history is None and not args.validate_only:
        python = get_test_python()
        if python.resolve() != Path(sys.executable).resolve():
            return subprocess.call(
                [str(python), "-B", str(Path(__file__).resolve()), *sys.argv[1:]]
            )
        validate_python_runtime()
    domains = ["pc", "interior"] if args.domain == "all" else [args.domain]
    rows = []
    summary = {}
    os.environ["HF_HUB_OFFLINE"] = "1"
    for domain in domains:
        cases = [r for r in load_cases(domain) if args.type in ("all", r["type"])]
        print(domain, len(cases), flush=True)
        if args.validate_only:
            continue
        if history is not None:
            results = [replay(case, history) for case in cases]
        else:
            results = list(evaluate(domain, cases, args.interior_cards))
        rows.extend(results)
        for kind in ("normal", "exception"):
            selected = [r for r in results if r["type"] == kind]
            if selected:
                summary[domain + "/" + kind] = summarize(selected)
    if args.validate_only:
        return 0
    from tests.rag_agent.evaluation.report import write_report

    prefix = "replay-" if history is not None else ""
    folder = args.output / (prefix + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    write_report(folder, rows, summary)
    print(folder, json.dumps(summary, indent=2))
    return int(any(r["status"] in ("Fail", "Blocked") for r in rows))


if __name__ == "__main__":
    sys.exit(main())
