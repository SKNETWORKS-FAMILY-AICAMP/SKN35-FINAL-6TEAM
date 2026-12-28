"""네트워크 없는 비용 계획. API가 반환한 실제 사용량이 아니다."""

import json
from collections import Counter
from functools import lru_cache

from overlap import OUT, PC, ROOT
from prepare_exam import checked, messages, retrieve
from tokenizers import Tokenizer

RATES = {"gpt-6-luna": (0.1, 0.5), "gpt-6.2-sol": (2, 10), "gpt-6.3-astra": (8, 40)}
# 로컬 토큰 추정 배율, 추론 포함 출력 두 호출 합계, PC와 인테리어 각각의 과거 V12 대비 처리시간 배율, 준비 시간
SCENARIOS = {
    "low": (0.8, 180, 1, 3, 0.25),
    "mid": (1, 400, 2, 6, 0.5),
    "high": (1.3, 900, 4, 12, 1),
}
KRW = 1450
H100 = 4.39


def price(n, tokens, seconds):
    rows = {}
    for setting, (mult, out, pc, room, warmup) in SCENARIOS.items():
        # 각 분야 절반, 문항마다 의도와 답변 두 번. 가동 중 디스크는 별도.
        hours = warmup + n * (pc + room) * seconds / 3600
        gpu = H100 * hours
        fees = {}
        for model, (unit_in, unit_out) in RATES.items():
            std = (tokens * mult * unit_in + n * out * unit_out) / 1e6
            fees[model] = {
                "standard_api": round(std, 2),
                "batch_api": round(std / 2, 2),
                "total_batch_gpu": round(gpu + std / 2, 2),
                "total_standard_gpu": round(gpu + std, 2),
                "batch_gpu_krw": round((gpu + std / 2) * KRW),
            }
        rows[setting] = {
            "gpu_hours": round(hours, 3),
            "gpu_usd": round(gpu, 2),
            "usd": fees,
        }
    return rows


def main():
    base = ROOT / "var/buildwise-serverless/base"
    tok = Tokenizer.from_file(str(next(base.glob("*/tokenizer.json"))))
    logs = [
        json.loads(p.read_bytes())
        for p in (PC / "reply-v12-retest/results").glob("*-v12.json")
    ]
    nprev = sum(len(row["answers"]) for row in logs)
    if nprev != 12500:
        raise ValueError("과거 추론량")
    seconds = sum(row["seconds"] for row in logs) / nprev

    @lru_cache(maxsize=40000)
    def count(s):
        return len(tok.encode(s, add_special_tokens=False).ids)

    stats = Counter()
    for q, g in checked():
        total = 0
        for stage in ("plan", "answer"):
            seq = messages(q, stage)
            total += sum(count(m["content"]) + 4 for m in seq) + 3
        for scope in ["core", "all"] if g["core"] else ["all"]:
            stats[scope, "n"] += 1
            stats[scope, "tokens"] += total
            stats[scope, "peak"] = max(stats[scope, "peak"], total)
    report = {
        "estimate_only": True,
        "krw_per_usd_assumption": KRW,
        "gpu_hour": H100,
        "v12_previous_gpu_seconds_per_answer": seconds,
        "proxies": [
            "input_multiplier",
            "output_tokens_both",
            "pc_time_multiplier",
            "interior_time_multiplier",
            "warmup_hours",
        ],
        "scenarios": SCENARIOS,
        "rates_per_million": RATES,
    }
    for scope in ("core", "all"):
        n = stats[scope, "n"]
        tokens = stats[scope, "tokens"]
        report[scope] = {
            "cases": n,
            "api_requests": 2 * n,
            "proxy_tokens": tokens,
            "avg_per_pair": round(tokens / n, 2),
            "max_per_pair": stats[scope, "peak"],
            "cost": price(n, tokens, seconds),
        }
        print(scope, n, tokens, report[scope]["cost"]["mid"], flush=True)
    (OUT / "budget.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf8"
    )
    # 가격·정답·라벨이 검색에 들어가지 않는 원문 질의 대조군
    hits = Counter()
    for q, g in checked():
        if g["evidence"]:
            key = q["domain"] + "/" + g["category"]
            ranked = retrieve(q["domain"], " ".join(q["turns"][::2]))
            hits[key, "queries"] += 1
            for n in (1, 3):
                hits[key, f"top{n}"] += int(g["evidence"] in ranked[:n])
    data = {
        s: {k: hits[s, k] for k in ("queries", "top1", "top3")} for s, _ in sorted(hits)
    }
    (OUT / "retrieval_control.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf8"
    )
    print(data)


if __name__ == "__main__":
    main()
