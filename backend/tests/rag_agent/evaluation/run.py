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
from tests.rag_agent.evaluation.retrieval import check_route, open_search  # noqa: E402


def evaluate(domain, cases, cards, cache=None, vector=False):
    with ExitStack() as stack:
        try:
            available, search = stack.enter_context(open_search(domain, cards, cache, vector))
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
                calls = None
                if case.get("route") in ("policy", "seller"):
                    mode, keys, calls = check_route(case)
                else:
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
            yield (
                case
                | {"mode": mode, "ms": ms}
                | score(case, keys, available, mode=mode, calls=calls)
            )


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
    if "domain" not in old and "kind" in old:
        old = old | {
            "domain": "pc" if old["id"].startswith("PC-") else "interior",
            "type": "exception" if old["kind"] == "예외 대응" else "normal",
        }
    if old.get("kind") != case.get("kind") or any(
        old[k] != case[k] for k in ("domain", "question", "type", "gold")
    ):
        return missing | score(case, [], set(), "질문 또는 기대 문단 변경 · 다시 검색 필요")
    keys = old["top5"]
    if (
        not isinstance(keys, list)
        or len(keys) > 5
        or not all(isinstance(k, str) and k.strip() for k in keys)
    ):
        raise ValueError(f"{case['id']} 검색 순위 형식 오류")
    # Earlier reports stored the corpus eligibility check as Blocked, not a corpus snapshot.
    error = (old.get("reason") or "기존 검색 불가") if old["status"] == "Blocked" else ""
    mode = old["mode"].removeprefix("replay/")
    return (
        case
        | {"mode": f"replay/{mode}", "ms": old["ms"]}
        | score(case, keys, set(case["gold"]), error, mode=mode, calls=old.get("calls"))
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-cache", type=Path, help="인테리어 BGE 캐시 위치")
    parser.add_argument("--domain", choices=["pc", "interior", "all"], default="all")
    parser.add_argument("--type", choices=["normal", "exception", "all"], default="all")
    parser.add_argument(
        "--interior-cards", action="store_true", help="인테리어 로컬 카드 키워드 검색"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--vector", action="store_true", help="MiniLM 벡터만 별도로 평가")
    group.add_argument("--validate-only", action="store_true")
    group.add_argument("--replay", type=Path, help="기존 results.json으로 재채점")
    group.add_argument(
        "--report-deployed", type=report_root, help="배포 기록 폴더에서 재호출 없이 보고서 생성"
    )
    group.add_argument("--deployed", action="store_true", help="배포 상담 요청 및 노출 출처 기록")
    group.add_argument("--replay-1221", action="store_true", help="12월 21일 검색 기록 재채점")
    parser.add_argument("--output", type=report_root, default=str(TESTS / "reports" / "rag"))
    args = parser.parse_args()
    if args.interior_cards and (
        args.replay or args.replay_1221 or args.deployed or args.vector or args.report_deployed
    ):
        parser.error("재채점 시 검색 방식을 변경할 수 없습니다.")
    if args.vector and args.type == "exception":
        parser.error("벡터 단독 비교는 정상 검색만 가능합니다.")
    history = read_history(args.replay) if args.replay else None
    if args.replay_1221:
        root = TESTS / "reports/1221/RAG_Agent"
        history = read_history(root / "pc_final.json") | read_history(root / "interior_bge.json")
    if history is None and not args.validate_only:
        python = get_test_python()
        if python.resolve() != Path(sys.executable).resolve():
            return subprocess.call(
                [str(python), "-B", str(Path(__file__).resolve()), *sys.argv[1:]]
            )
        validate_python_runtime()
    domains = ["pc", "interior"] if args.domain == "all" else [args.domain]
    today = TESTS / "reports" / datetime.now().strftime("%y%m%d") / "RAG_Agent"
    if args.output == TESTS / "reports/rag":
        args.output = today
    if args.deployed or args.report_deployed:
        from tests.rag_agent.evaluation.deployed import collect, read_saved, save_deployed

        scope = [
            c for domain in domains for c in load_cases(domain) if args.type in ("all", c["type"])
        ]
        folder = args.report_deployed or args.output / "deployed"
        saved = read_saved(folder, scope) if args.report_deployed else collect(folder, scope)
        return save_deployed(folder, scope, saved)
    rows = []
    summary = {}
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["BUILDWISE_RAG_MODEL_CACHE"] = str(TESTS.parent / ".venv/rag-model-cache")
    os.environ["BUILDWISE_RAG_ENCODER_PYTHON"] = ""
    os.environ["BUILDWISE_RAG_LOCAL_PREVIEW"] = "0"
    for domain in domains:
        cases = [r for r in load_cases(domain) if args.type in ("all", r["type"])]
        if args.vector:
            cases = [c for c in cases if c["type"] == "normal"]
        print(domain, len(cases), flush=True)
        if not cases:
            continue
        if args.validate_only:
            continue
        if history is not None:
            results = [replay(case, history) for case in cases]
        else:
            results = list(
                evaluate(domain, cases, args.interior_cards, args.model_cache, args.vector)
            )
        rows.extend(results)
        for kind in ("normal", "exception"):
            selected = [r for r in results if r["type"] == kind]
            if selected:
                summary[domain + "/" + kind] = summarize(selected)
    if args.validate_only:
        return 0
    if not rows:
        parser.error("선택된 평가 질문이 없습니다.")
    from tests.rag_agent.evaluation.report import write_report

    prefix = (
        "replay-"
        if history is not None
        else "vector-"
        if args.vector
        else "cards-"
        if args.interior_cards
        else ""
    )
    folder = args.output / (prefix + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    write_report(folder, rows, summary)
    print(folder, json.dumps(summary, indent=2))
    return int(any(r["status"] in ("Fail", "Blocked") for r in rows))


if __name__ == "__main__":
    sys.exit(main())
