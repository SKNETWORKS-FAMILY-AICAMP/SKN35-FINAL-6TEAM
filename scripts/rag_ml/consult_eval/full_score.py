"""완료한 사전 평가와 본시험 파일을 합쳐 같은 정답, 검색기, 답변 규칙으로 비교한다."""

import argparse
import csv
import json
import os
from collections import Counter, defaultdict

from compare import assess, input_id, load, paired, select_cases
from full_inputs import FULL, PILOT, N, encode, read, verified
from full_results import RECEIPT, check, expected
from pilot_report import fields_only
from pilot_sol import STAGES


def sol_outputs():
    all_rows = load(PILOT / "sol.jsonl")
    usage = Counter()
    states = Counter()
    seen = set()
    for i in range(24):
        want = {r["custom_id"] for r in read(verified(f"sol-input-{i:02d}.jsonl"))}
        for row in read(FULL / f"sol-responses-{i:02d}.jsonl"):
            want.remove(row["custom_id"])
            ident, stage = row["custom_id"].rsplit("-", 1)
            if (
                row["custom_id"] in seen
                or stage not in STAGES
                or not row["model"].startswith("gpt-6.2-sol")
            ):
                raise ValueError("Batch 결과 중복 또는 모델 오류")
            seen.add(row["custom_id"])
            states[row["state"]] += 1
            item = all_rows.setdefault(ident, {})
            if stage in item:
                raise ValueError("기존 응답 중복")
            item[stage] = row["text"]
            u = row["usage"]
            usage["input"] += u["input_tokens"]
            usage["output"] += u["output_tokens"]
            usage["cached"] += u["input_tokens_details"].get("cached_tokens", 0)
            usage["write"] += u["input_tokens_details"].get("cache_write_tokens", 0)
        if want:
            raise ValueError("Batch 응답 누락")
    if len(seen) != 2 * N or len(all_rows) != 48000 or usage["write"]:
        raise ValueError("접수 범위 또는 캐시 단가 확인")
    cost = (
        usage["input"] - usage["cached"] + usage["cached"] * 0.05 + usage["output"] * 5
    ) / 1e6
    print("GPT", states, usage, cost, flush=True)
    (FULL / "batch_cost.json").write_bytes(
        encode({"states": states, "tokens": usage, "usd": cost})
    )
    return all_rows


def local_outputs():
    all_rows = load(PILOT / "buildwise.jsonl")
    for block, plan in zip(read(RECEIPT), expected(), strict=True):
        check(block, plan)
        for row in block:
            if row["id"] in all_rows:
                raise ValueError("GPU 문항 중복")
            all_rows[row["id"]] = row
    if len(all_rows) != 48000:
        raise ValueError("GPU 회수 건수")
    return all_rows


def summarize(model):
    result = local_outputs() if model == "buildwise" else sol_outputs()
    path = FULL / (model + "_scored.jsonl")
    part = path.with_suffix(".tmp")
    with part.open("wb") as f:
        for j, (q, g) in enumerate(select_cases("all"), 1):
            ident = q["id"]
            row = result.pop(ident)
            if "input_hash" in row and row["input_hash"] != input_id(q):
                raise ValueError("해시 불일치")
            metrics = assess(q, g, row) | fields_only(q, g, row["plan"])
            f.write(encode({"id": ident, "metrics": metrics, "answer": row["answer"]}))
            if j % 6000 == 0:
                print("채점", model, j, flush=True)
    if result:
        raise ValueError("범위 외 문항")
    part.replace(path)


def safe(cell):
    return (
        "'" + cell
        if isinstance(cell, str) and cell.lstrip().startswith(("=", "+", "-", "@"))
        else cell
    )


def table():
    stats = defaultdict(list)
    file = FULL / "questions_compare.csv"
    a, b = [read(FULL / (m + "_scored.jsonl")) for m in ("buildwise", "sol")]
    with file.with_suffix(".tmp").open("w", encoding="utf-8-sig", newline="") as fp:
        out = csv.writer(fp)
        out.writerow(
            [
                "문항",
                "분야",
                "유형",
                "고객 대화",
                "제공 근거",
                "BUILDWISE 답변",
                "GPT-6.2 Sol 답변",
                "자체 자동 통과",
                "Sol 자동 통과",
            ]
        )
        for (q, g), x, y in zip(select_cases("all"), a, b, strict=True):
            if (
                not q["id"] == x["id"] == y["id"]
                or x["metrics"].keys() != y["metrics"].keys()
            ):
                raise ValueError("대응 문항 오류")
            left, right = x["metrics"], y["metrics"]
            d = q["domain"]
            c = g["category"]
            group = d + "/" + c + "/" + g["family"]
            sections = ["all", d, d + "/" + c]
            if g["core"]:
                sections.extend(["core", d + "/core"])
            for metric in left:
                for section in sections:
                    stats[section, metric].append((left[metric], right[metric], group))
            out.writerow(
                map(
                    safe,
                    [
                        q["id"],
                        d,
                        c,
                        "\n".join(q["turns"]),
                        q["facts"],
                        x["answer"],
                        y["answer"],
                        left["answer_rules"],
                        right["answer_rules"],
                    ],
                )
            )
    scores = defaultdict(dict)
    for (k, m), v in stats.items():
        scores[k][m] = paired(v)
    if (
        scores["all"]["answer_rules"]["n"] != 48000
        or scores["all"]["items_top3"]["n"] != 6000
        or any(
            scores[d + "/core"]["answer_rules"]["n"] != 6000 for d in ("pc", "interior")
        )
    ):
        raise ValueError("평가 모수")
    file.with_suffix(".tmp").replace(file)
    (FULL / "summary.json").write_text(
        json.dumps({"scores": scores}, ensure_ascii=False, indent=2)
    )
    print("완료", scores["all"]["answer_rules"])


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=["buildwise", "sol", "table"])
    arg = parser.parse_args()
    if arg.model == "table":
        table()
    else:
        summarize(arg.model)
