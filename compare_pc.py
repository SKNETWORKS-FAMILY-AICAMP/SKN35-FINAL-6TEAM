"""학습 완료 후 로컬 상담을 검수하거나 같은 판매점 설문으로 세 상담 방식을 비교한다."""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from statistics import mean
from unittest.mock import patch

import train_pc

HERE = train_pc.RUNNER.parent
sys.path[:0] = [str(HERE), str(train_pc.ROOT / "backend")]

import catalog_benchmark as bench
import demo
import evaluate_local
import serve_intent
from blind import RUN, identify, local_env, write_report
from run import EXTRA_VALIDATIONS, dumps, unique_fields

MODES = {"local": "로컬", "openai": "OpenAI", "hybrid": "혼합"}


def listening():
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", 18762)) == 0


@contextmanager
def model_server(run, folder):
    process = None
    try:
        if not listening():
            print(f"{run} 모델을 GPU에 불러옵니다.", flush=True)
            process = subprocess.Popen(
                [
                    str(train_pc.PYTHON),
                    "-B",
                    "-X",
                    "utf8",
                    "-u",
                    str(HERE / "serve_intent.py"),
                    "--dataset",
                    run.split("/")[0],
                    "--run",
                    folder.name,
                ],
                cwd=train_pc.ROOT,
                env={**os.environ, **local_env(run)},
            )
            deadline = time.monotonic() + 300
            while not listening():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise ValueError(
                        "로컬 서버 시작 실패. 위의 CUDA 환경과 모델 로드 기록을 확인하세요."
                    )
                time.sleep(0.5)
        worker = identify(run)
        checksum = serve_intent.verify(folder, worker.revision, folder.parents[1])
        if worker.adapter_sha256 != checksum:
            raise ValueError("실행 중인 모델과 저장된 어댑터가 다릅니다.")
        yield worker
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def passed(event):
    result = event["result"]
    return result["stage"] == "completed" and not result.get("error")


def ratio(n, total):
    return f"{n}/{total} ({n / total:.0%})" if total else "—"


def report(worker, cases, records, summaries, limit, status):
    common = [
        case
        for case in cases
        if all(case in records[m] and passed(records[m][case]) for m in MODES)
    ]
    total_calls = sum(e["calls"] for rows in records.values() for e in rows.values())
    lines = [
        "# PC 상담 견적 비교",
        "",
        f"{status} · {worker.model} · 집계된 OpenAI 요청 {total_calls}/{limit}회",
        "",
        "| 방식 | 평가 건수 | 견적 완료 | 추천 위임 인식 | 예산 이내 견적 | 검증 PASS | 공통 성공 평균 | OpenAI 요청 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mode, title in MODES.items():
        rows = records[mode]
        results = [e["result"] for e in rows.values()]
        count = len(rows)
        completed = sum(passed(e) for e in rows.values())
        actions = sum(r.get("action") == "apply_recommended_build" for r in results)
        quotes = [r for r in results if "amount" in r]
        budget = sum(r["amount"] <= r["budget"] for r in quotes)
        valid = sum(r["status"] == "PASS" for r in quotes)
        average = f"{mean(rows[c]['seconds'] for c in common):.1f}초" if common else "—"
        calls = sum(e["calls"] for e in rows.values())
        lines.append(
            f"| {title} | {count}/{len(cases)} | {ratio(completed, count)} | {ratio(actions, count)} "
            f"| {ratio(budget, len(quotes))} | {ratio(valid, len(quotes))} | {average} | {calls} |"
        )
    lines += [
        "",
        (
            f"세 방식 모두 완료한 {len(common)}건만 평균 시간에 포함합니다. "
            "예산과 검증 비율의 분모는 견적 응답을 받은 건수입니다."
        ),
        "",
        "| 설문 | 방식 | 결과 / 중단 단계 | 견적 금액 | 소요 시간 | OpenAI 요청 |",
        "|---|---|---|---:|---:|---:|",
    ]
    for case in cases:
        for mode, title in MODES.items():
            label = f"{case} {bench.CASES[case][0]}만 원"
            event = records[mode].get(case)
            if not event:
                lines.append(f"| {label} | {title} | 미실행 | — | — | — |")
                continue
            result = event["result"]
            outcome = (
                "완료"
                if passed(event)
                else f"{result['stage']} · {result.get('error', '미완료')}"
            )
            outcome = " ".join(outcome.replace("|", "/").splitlines())
            amount = f"{result['amount']:,}원" if "amount" in result else "—"
            lines.append(
                f"| {label} | {title} | {outcome} | {amount} | {event['seconds']}초 | {event['calls']} |"
            )
    for mode, summary in summaries.items():
        models = ", ".join(summary["models"]) or (
            "응답 없음" if summary["calls"] else "사용 안 함"
        )
        local = summary["local_calls"]
        lines.append(
            f"\n- {MODES[mode]} · 로컬 의도 {local.get('plan', 0)}회 · "
            f"로컬 생성 {local.get('structured', 0)}회 · OpenAI 모델 {models}"
        )
    return "\n".join(lines) + "\n"


def compare(worker, cases, limit, output):
    records = {mode: {} for mode in MODES}
    summaries = {}
    remaining = limit
    status = "비교 중단"
    print(f"로컬 실행 기록 {output}", flush=True)
    with (output / "events.jsonl").open("x", encoding="utf8") as log:

        def record(**event):
            print(
                json.dumps({"mode": mode, **event}, ensure_ascii=False),
                file=log,
                flush=True,
            )
            if "result" in event:
                result = event["result"]
                records[mode][result["case"]] = event
                print(
                    f"{MODES[mode]} {len(records[mode])}/{len(cases)} · {result['case']} · "
                    f"{result.get('error') or result['stage']} · {event['seconds']}초",
                    flush=True,
                )

        try:
            for mode, title in MODES.items():
                if identify(worker.model) != worker:
                    raise ValueError("비교 중 PC 모델이 변경됐습니다.")
                print(f"\n{title} 평가 시작", flush=True)
                args = ["--live", "--mode", mode, "--call-limit", str(remaining)]
                for case in cases:
                    args.extend(["--case", case])
                if mode != "openai":
                    args.extend(["--expected-run", worker.model])
                env = (
                    local_env(worker.model)
                    if mode == "local"
                    else {"BUILDWISE_PC_PROVIDER": "openai"}
                )
                with patch.dict(os.environ, env), patch.object(bench, "emit", record):
                    summary = bench.benchmark(args)
                summaries[mode] = summary
                calls = sum(summary["calls"].values())
                remaining -= calls
                if calls != sum(summary["models"].values()):
                    status = "OpenAI 응답 오류로 추가 호출 중단"
                    break
                if remaining <= 0 and (
                    mode != "hybrid" or len(records[mode]) < len(cases)
                ):
                    status = "OpenAI 요청 상한 도달"
                    break
            else:
                if identify(worker.model) != worker:
                    raise ValueError("비교 중 PC 모델이 변경됐습니다.")
                status = "비교 완료"
        finally:
            table = report(worker, cases, records, summaries, limit, status)
            path = write_report(worker.model, f"comparison-{output.name}.md", table)
            print(f"\n{table}\n결과표 {path}", flush=True)
    return status == "비교 완료" and all(
        s["completed"] == len(cases) for s in summaries.values()
    )


def check_validation(data, folder, splits):
    """완료 파일은 마지막 자동 검증보다 먼저 생기므로 검증 결과도 대조한다."""
    info = json.loads(
        (data / "manifest.json").read_text("utf8"), object_pairs_hook=unique_fields
    )
    if info["dataset"] != data.name:
        raise ValueError("학습 데이터 버전이 다릅니다.")
    rows = serve_intent.check(data)
    expected = dict(evaluate_local.development_sets(data.name.removeprefix("intent-")))
    if expected.keys() != set(splits):
        raise ValueError("개발 문항과 자동 검증의 분할이 다릅니다.")
    for split in splits:
        authored = {r["group"]: r for r in rows[split] if r["task"] == "plan"}
        if authored != {r["group"]: r for r in expected[split]}:
            raise ValueError(f"{split} 학습 시점과 현재 검증 문항이 다릅니다.")
        metrics = json.loads(
            (folder / f"{split}-metrics.json").read_text("utf8"),
            object_pairs_hook=unique_fields,
        )
        for task in serve_intent.PROMPTS:
            count = sum(row["task"] == task for row in rows[split])
            for label in ("base", "adapter"):
                item = metrics[task][label]
                value = item["exact_match"]
                if (
                    not count
                    or type(item["n"]) is not int
                    or item["n"] != count
                    or type(value) not in (int, float)
                    or not 0 <= value <= 1
                ):
                    raise ValueError(f"{split} {task} 자동 검증 기록이 불완전합니다.")


def review(worker, surveys, chats, output):
    """측정값은 그대로 남기고, 추론 오류와 미완료 시연을 구분한다."""
    print(f"로컬 검수 기록 {output}", flush=True)
    lines = [f"# PC 로컬 상담 검수 · {worker.model}", ""]
    ok = True
    pending = {
        "validation",
        *EXTRA_VALIDATIONS[f"intent-{worker.model.split('/')[0]}"],
        "retrieval",
    }
    with (
        (output / "events.jsonl").open("x", encoding="utf8") as log,
        patch.object(
            bench.advisor,
            "_request_openai",
            side_effect=AssertionError("외부 호출 금지"),
        ),
        patch.object(
            bench.advisor.llm,
            "request_openai",
            side_effect=AssertionError("외부 호출 금지"),
        ),
    ):

        def record(event):
            print(dumps(event), file=log, flush=True)

        def note(text):
            print(text, flush=True)
            lines.append(f"- {text}")

        record({"worker": worker.model_dump()})
        for result in evaluate_local.reports(worker, retrieval=True):
            record(result)
            if result["failures"]:
                ok = False
            if "metrics" in result:
                pending.remove(result["split"])
                m = result["metrics"]
                note(
                    f"{result['split']} · {m['n']}건 · 의도 {m['accuracy']:.1%} · "
                    f"전체 조건 일치 {m['exact_match']:.1%} · 호출 오류 {result['failures']}건"
                )
            else:
                pending.remove("retrieval")
                r = result["retrieval"]
                note(
                    f"정답 문서 검색 {r['retrieved']}/{r['answerable']} · 인용 {r['cited']}/{r['answerable']} · "
                    f"근거 부족 문항 무인용 {r['no_citation']}/{r['insufficient']} · 오류 {r['failures']}건"
                )
                if r["misses"]:
                    ok = False
        if pending:
            raise ValueError("검수에서 누락된 단계 " + ", ".join(sorted(pending)))
        with bench.TestClient(
            bench.create_app(), headers={"X-Buildwise-Customer-Session": "guest"}
        ) as client:
            for kind, cases in (("대화", chats), ("견적", surveys)):
                passed = 0
                for name, case in cases.items():

                    def send(event, name=name, kind=kind):
                        record({"stage": kind, "case": name, **event})

                    if kind == "대화":
                        success = demo.review_dialogue(client, worker, case, send)
                    else:
                        success = demo.execute(
                            client,
                            worker.model,
                            demo.Request(case=name),
                            surveys,
                            send,
                            expected_worker=worker,
                        )
                    passed += success
                    note(f"{kind} {name} · {'PASS' if success else 'FAIL'}")
                note(f"{kind} 통과 {passed}/{len(cases)}")
                if not cases or passed != len(cases):
                    ok = False
        if identify(worker.model) != worker:
            raise ValueError("검수 중 워커가 변경됐습니다.")
        note(
            f"세부 오답과 실패 단계는 실행 PC의 {output.name}/events.jsonl에 기록했습니다."
        )
        note("의도 정확도는 별도 측정값입니다.")
        note(f"호출·검색·시연 검사 결과 {'PASS' if ok else 'FAIL'}")
        record({"completed": True, "checks_passed": ok})
    path = write_report(
        worker.model, f"review-{output.name}.md", "\n".join(lines) + "\n"
    )
    print(f"결과표 {path}", flush=True)
    return ok


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--local-only", action="store_true", help="로컬 모델만 종합 검수합니다."
    )
    mode.add_argument(
        "--allow-paid",
        action="store_true",
        help="OpenAI에 설문과 상품 근거를 전송하고 유료 호출을 허용합니다.",
    )
    parser.add_argument(
        "--dataset",
        choices=[key.removeprefix("intent-") for key in EXTRA_VALIDATIONS],
        default="v4",
    )
    parser.add_argument("--run", help="학습 실행명. 생략하면 해당 버전의 기본 이름")
    parser.add_argument("--case", choices=bench.DEFAULT_CASES, help="한 건만 비교")
    parser.add_argument(
        "--call-limit", type=int, default=210, help="두 유료 방식의 합산 요청 상한"
    )
    args = parser.parse_args(argv)
    if not 1 <= args.call_limit <= 210:
        parser.error("전체 OpenAI 요청 상한은 1~210회입니다.")
    if args.local_only and args.case:
        parser.error("종합 검수는 모든 설문을 실행합니다.")
    dataset = args.dataset
    name = f"pc-{dataset}" if args.run is None else args.run
    run = RUN.validate_python(f"{dataset}/{name}")
    data = serve_intent.DATA.parent / f"intent-{dataset}"
    folder = data / "runs" / name
    splits = ("validation", *EXTRA_VALIDATIONS[data.name])
    for filename in ("complete.json", *(f"{s}-metrics.json" for s in splits)):
        if not (folder / filename).is_file():
            raise ValueError(
                f"{folder / filename} 없음. 학습과 모든 검증이 끝난 뒤 실행하세요."
            )
    if args.local_only:
        check_validation(data, folder, splits)
        surveys, chats = demo.scenarios(), demo.dialogues()
    elif not (bench.advisor.llm.settings().get("OPENAI_API_KEY") or "").strip():
        raise ValueError("저장소 루트 .env에서 OPENAI_API_KEY를 확인하세요.")
    shop = bench.parts_db
    if not shop.load_catalog(shop.SHOP_COMPANY_ID, category="cpu", limit=1).parts:
        raise ValueError("판매점 DB에 구매 가능한 CPU가 없습니다.")
    if args.local_only:
        with (
            patch.dict(os.environ, local_env(run)),
            model_server(run, folder) as worker,
        ):
            output = (
                data.parent / "demo" / run / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            )
            output.mkdir(parents=True)
            return 0 if review(worker, surveys, chats, output) else 1
    cases = [args.case] if args.case else list(bench.DEFAULT_CASES)
    print(
        f"방식별 {len(cases)}건 · OpenAI 유료 요청 총 {args.call_limit}회 이내",
        flush=True,
    )
    with model_server(run, folder) as worker:
        output = folder / "comparisons" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        output.mkdir(parents=True)
        return 0 if compare(worker, cases, args.call_limit, output) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("사용자가 비교를 중단했습니다.")
    except (
        OSError,
        ValueError,
        KeyError,
        subprocess.SubprocessError,
        bench.parts_db.PartsCatalogError,
    ) as exc:
        raise SystemExit(f"실행 중단 · {exc}") from None
