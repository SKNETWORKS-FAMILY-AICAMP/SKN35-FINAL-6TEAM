"""실측한 입력·출력과 GPU 처리시간을 분야와 문항 유형의 모집단 건수로 가중한다."""

import csv
import json
import math
from collections import Counter, defaultdict
from statistics import mean, median

from compare import assess, compare, load, paired, select_cases
from overlap import OUT, lines
from pilot_pod import verify_receipt
from pilot_sol import RUN, STAGES, pilot
from prepare_exam import retrieve
from run import unique_fields


def relaxed(s):
    try:
        obj = json.loads(s, object_pairs_hook=unique_fields)
    except (ValueError, TypeError):
        return s
    if not isinstance(obj, dict):
        return s
    return json.dumps(
        {k: v for k, v in obj.items() if k not in ("items", "keep") or v != []},
        ensure_ascii=False,
    )


def fields_only(q, g, raw):
    # 보조 진단. 다른 필드의 형식 오류가 있어도 실제로 출력된 의도와 검색어만 판정한다.
    try:
        data = json.loads(raw, object_pairs_hook=unique_fields)
        if not isinstance(data, dict):
            data = {}
    except (ValueError, TypeError):
        data = {}
    result = {"intent_field": data.get("intent") == g["plan"]["intent"]}
    if g["evidence"]:
        parts = data.get("items", [])
        if not isinstance(parts, list) or not all(isinstance(s, str) for s in parts):
            parts = []
        ranked = retrieve(q["domain"], " ".join(parts))
        result["items_top1"] = g["evidence"] in ranked[:1]
        result["items_top3"] = g["evidence"] in ranked
    return result


def timing(v):
    return {
        "n": len(v),
        "mean_s": mean(v),
        "p50_s": median(v),
        "p95_s": sorted(v)[math.ceil(len(v) * 0.95) - 1],
    }


def fees(call):
    u = call["usage"]
    detail = u["input_tokens_details"]
    if (
        call["tier"] != "default"
        or detail.get("cache_write_tokens")
        or detail["cached_tokens"]
    ):
        raise ValueError("요율 확인 필요")
    return (u["input_tokens"] * 2 + u["output_tokens"] * 10) / 1e6


def projections(pairs, counts):
    sample = Counter(x["cell"] for x in pairs)
    if set(sample) != set(counts) or set(sample.values()) != {20}:
        raise ValueError("표본 불일치")
    weighted = {}
    for name in ("gpu_batch", "gpu_single", "api_usd"):
        cells = defaultdict(list)
        for x in pairs:
            if x[name] is not None:
                cells[x["cell"]].append(x[name])
        weighted[name] = sum(mean(cells[k]) * n for k, n in counts.items())
    return weighted


def write_table(values, reviews, bw, sol):
    items = {q["id"]: q for q in pilot()}

    def cell(s):
        return (
            "'" + s
            if isinstance(s, str) and s.lstrip().startswith(("=", "+", "-", "@"))
            else s
        )

    with (RUN / "questions_compare.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as f:
        table = csv.writer(f)
        table.writerow(
            [
                "ID",
                "분야와 유형",
                "대화",
                "제공 근거",
                "BUILDWISE 답변",
                "Sol 답변",
                "자체 자동 통과",
                "Sol 자동 통과",
                "자체 표본 검토",
                "Sol 표본 검토",
                "자체 단독 처리 초",
                "Sol 두 요청 초",
                "Sol 비용 USD",
            ]
        )
        for x in values:
            i = x["id"]
            chat = items[i]["answer"]
            notes = []
            for model in ("buildwise", "sol"):
                grade = reviews.get((i, model))
                notes.append((grade["issue"] or "충족") if grade else "")
            table.writerow(
                map(
                    cell,
                    [
                        i,
                        x["cell"],
                        "\n".join(m["role"] + " " + m["content"] for m in chat[1:]),
                        chat[0]["content"].partition("\n")[2],
                        bw[i]["answer"],
                        sol[i]["answer"],
                        x["buildwise"]["answer_rules"],
                        x["sol"]["answer_rules"],
                        *notes,
                        x["gpu_single"],
                        x["sol_s"],
                        x["api_usd"],
                    ],
                )
            )


def report():
    left = RUN / "buildwise.jsonl"
    right = RUN / "sol.jsonl"
    official = RUN / "paired"
    if not official.exists():
        compare("pilot", left, right, official)
    bw, sol = map(load, (left, right))
    local = list(lines(RUN / "gpu_calls.jsonl"))
    verify_receipt(local, pilot())
    gpu = {(r["id"], r["stage"]): r for r in local}
    records = list(lines(RUN / "sol_calls.jsonl"))
    cloud = {(r["id"], r["stage"]): r for r in records}
    if len(records) != 480 or gpu.keys() != cloud.keys():
        raise ValueError("결과 수 불일치")
    metrics = defaultdict(list)
    values = []
    with (RUN / "by_question.jsonl").open("w", encoding="utf8") as f:
        for q, g in select_cases("pilot"):
            i = q["id"]
            dom = q["domain"]
            key = dom + "/" + g["category"]
            a, b = bw[i], sol[i]
            if not all(
                a[s] == gpu[i, s]["text"] and b[s] == cloud[i, s]["text"]
                for s in STAGES
            ):
                raise ValueError("원본 불일치")
            row = {"id": i, "cell": key}
            for name, m in [("buildwise", a), ("sol", b)]:
                strict = assess(q, g, m)
                extra = assess(q, g, {**m, "plan": relaxed(m["plan"])})
                row[name] = (
                    strict
                    | fields_only(q, g, m["plan"])
                    | {
                        "without_empty_" + k: v
                        for k, v in extra.items()
                        if k in ("plan_valid", "intent", "conditions", "top1", "top3")
                    }
                )
            for metric, v in row["buildwise"].items():
                for level in (dom, key, "all"):
                    metrics[level, metric].append(
                        (v, row["sol"][metric], key + "/" + g["family"])
                    )
            single = gpu[i, "plan"]["group_size"] == 1
            row["gpu_single"] = (
                sum(gpu[i, s]["seconds"] for s in STAGES) if single else None
            )
            row["gpu_batch"] = (
                None if single else sum(gpu[i, s]["share_seconds"] for s in STAGES)
            )
            row["api_usd"] = sum(fees(cloud[i, s]) for s in STAGES)
            row["sol_s"] = sum(cloud[i, s]["seconds"] for s in STAGES)
            values.append(row)
            print(json.dumps(row, ensure_ascii=False), file=f)
    stats = {}
    for (level, metric), v in metrics.items():
        stats.setdefault(level, {})[metric] = paired(v)
    latency = {}
    for d in ("all", "pc", "interior"):
        selected = [x for x in values if d == "all" or x["cell"].startswith(d + "/")]
        one = [x for x in selected if x["gpu_single"] is not None]
        latency[d] = {
            "gpu": timing([x["gpu_single"] for x in one]),
            "sol_same": timing([x["sol_s"] for x in one]),
            "sol_all": timing([x["sol_s"] for x in selected]),
            "bulk_seconds_per_pair": mean(
                x["gpu_batch"] for x in selected if x["gpu_batch"] is not None
            ),
        }
    counts = json.loads((OUT / "manifest.json").read_bytes())["counts"]
    forecast_rows = [row.copy() for row in values]
    cold_extra = 0
    for d in ("pc", "interior"):
        singles = [
            r
            for r in forecast_rows
            if r["cell"].startswith(d + "/") and r["gpu_single"] is not None
        ]
        first = singles[0]
        if len(singles) != 24 or first["id"] != next(
            r["id"] for r in local if r["domain"] == d
        ):
            raise ValueError("단독 처리 순서")
        warm = [x["gpu_single"] for x in singles[1:]]
        latency[d]["first_s"] = first["gpu_single"]
        latency[d]["warm"] = timing(warm)
        latency[d]["sol_matched_warm"] = timing([x["sol_s"] for x in singles[1:]])
        cold_extra += max(0, first["gpu_single"] - mean(warm))
        first["gpu_single"] = None
    pred = projections(forecast_rows, counts)
    pred["cold_extra_s"] = cold_extra
    info = json.loads((RUN / "stopped.json").read_bytes())
    if info["state"] not in ("STOPPED", "EXITED"):
        raise ValueError("종료 확인")
    price = float(info["rate"])
    calls_sec = sum(r["share_seconds"] for r in local)
    extra_sec = max(0, info["elapsed"] - calls_sec) + cold_extra
    for mode in ("gpu_batch", "gpu_single"):
        pred[mode + "_hours"] = (pred[mode] + extra_sec) / 3600
        pred[mode + "_usd"] = pred[mode + "_hours"] * price
    pred["batch_total_usd"] = pred["gpu_batch_usd"] + pred["api_usd"] / 2
    pred["standard_total_usd"] = pred["gpu_batch_usd"] + pred["api_usd"]
    cost = {
        "input": sum(r["usage"]["input_tokens"] for r in records),
        "output": sum(r["usage"]["output_tokens"] for r in records),
        "reasoning": sum(
            r["usage"]["output_tokens_details"]["reasoning_tokens"] for r in records
        ),
        "api_usd": sum(fees(r) for r in records),
        "gpu_wall_s": info["elapsed"],
        "gpu_calls_s": calls_sec,
        "gpu_balance_delta": info["balance_delta"],
        "gpu_rate": price,
    }
    final_check = RUN / "billing_check.json"
    if final_check.exists():
        latest = json.loads(final_check.read_bytes())
        if latest["state"] != "EXITED" or latest["volume"]:
            raise ValueError("최종 정지·볼륨 상태")
        cost["at_stop_balance_delta"] = cost["gpu_balance_delta"]
        cost["gpu_balance_delta"] = latest["balance_delta"]
        cost["pod_billing_rows"] = len(latest["records"])
    cost["combined_usd"] = cost["api_usd"] + cost["gpu_balance_delta"]
    if (RUN / "sample_review.jsonl").exists():
        reviews = {(x["id"], x["model"]): x for x in lines(RUN / "sample_review.jsonl")}
        if set(reviews) != {
            (x["id"], m)
            for x in values
            if x["gpu_single"] is not None
            for m in ("buildwise", "sol")
        }:
            raise ValueError("검토 표본 불일치")
        write_table(values, reviews, bw, sol)
    data = {"scores": stats, "speed": latency, "pilot": cost, "forecast": pred}
    (RUN / "summary.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    for level in ("all", "pc", "interior"):
        print(
            level,
            {
                k: (v["buildwise_n"], v["other_n"], v["n"])
                for k, v in stats[level].items()
            },
        )
    print(latency, cost, pred)


if __name__ == "__main__":
    report()
