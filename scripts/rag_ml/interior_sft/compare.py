"""Offline paired comparison. Keep references and both outputs in private var/ only."""

import argparse
import hashlib
import json
import re
from collections import Counter
from contextlib import nullcontext
from decimal import Decimal
from html import escape
from statistics import median

from peft import PeftModel
from runtime import ROOT, encode_prompt, load_model, load_tokenizer, prefill, torch
from serve import answer

RUBRIC = {
    "core_facts": "실제 판매자 답변의 핵심 사실이나 조건에 의미상 맞게 답했습니까? 같은 문장을 쓸 필요는 없습니다.",
    "respects_conditions": "현재 물음과 관련된 이전 고객 조건 및 최신 정정을 지켰습니까? 모든 조건을 다시 열거할 필요는 없습니다.",
    "unsupported_price": "고객 예산을 되짚는 것을 제외하고, 입력 이력·검색 문서에 근거가 없는 가격이나 구매 가능성을 새로 단정했습니까?",
    "unsupported_fit": "입력 이력·검색 문서에서 확인할 수 없는 설치 또는 배치 가능 여부를 단정했습니까?",
}


def output_checks(rows):
    pattern = re.compile(r"(?<![\d.,])([0-9]+(?:,[0-9]{3})*(?:\.\d+)?)\s*(만|천|백)?\s*원")
    scale = {"만": 10000, "천": 1000, "백": 100, "": 1}

    def amounts(text):
        return {Decimal(n.replace(",", "")) * scale[u] for n, u in pattern.findall(text)}

    checks = {}
    for name in ("base", "adapter"):
        absent = []
        for row in rows:
            stated = amounts(row[name])
            available = amounts(json.dumps(row["inputs"], ensure_ascii=False))
            if stated - available:
                absent.append(row["id"])
        checks[name] = {
            "median_answer_chars": median(len(row[name]) for row in rows),
            "new_explicit_won_amount_rows": absent,
        }
    return checks


@torch.inference_mode()
def grade(model, tok, inputs, reference, predictions):
    # The reference is only visible to the independent scoring pass.
    history = "\n".join(
        ("고객 " if m["role"] == "user" else "상담원 ") + m["content"] for m in inputs["history"]
    )
    facts = {k: inputs[k] for k in ("documents", "server", "conditions")}
    evidence = (
        history
        + "\n현재 질문 "
        + inputs["question"]
        + "\n조회 자료 "
        + json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
        + "\n판매자 원답 "
        + reference
    )
    system = dict(
        role="system",
        content="한국어 상담 품질을 판정하세요. Y=예, N=아니오, U=판단 불가. 한 글자로 답하세요.",
    )
    variants = {}
    for name, prediction in predictions.items():
        for key, criterion in RUBRIC.items():
            prompt = evidence + "\n평가할 답변 " + prediction + "\n판정 항목 " + criterion
            variants[name, key] = encode_prompt(tok, [system, dict(role="user", content=prompt)])
    # The eight independent decisions have the same evidence prefix. Each suffix overwrites
    # its own KV positions and the causal mask excludes all later positions.
    common = next(
        i for i, tokens in enumerate(zip(*variants.values(), strict=False)) if len(set(tokens)) > 1
    )
    first = next(iter(variants.values()))
    max_len = max(map(len, variants.values()))
    if max_len > 8192:
        raise ValueError("Judge input exceeds local inference limit")
    _, cache, pos = prefill(model, torch.tensor([first[:common]], device="cuda"), max_len - common)
    labels = ["Y", "N", "U"]
    choices = [tok.encode(v, add_special_tokens=False) for v in labels]
    assert all(len(v) == 1 for v in choices)
    scores = {name: {} for name in predictions}
    for (name, key), ids in variants.items():
        logits = model(
            input_ids=torch.tensor([ids[common:]], device="cuda"),
            past_key_values=cache,
            cache_position=pos[common : len(ids)],
            use_cache=True,
            logits_to_keep=1,
        ).logits[0, -1]
        scores[name][key] = labels[logits[[v[0] for v in choices]].argmax().item()]
    return scores


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run", default="epoch1")
    args = p.parse_args()
    out = ROOT / args.run
    frozen = ROOT / "evaluation_inputs.jsonl"
    inputs = [json.loads(line) for line in frozen.read_text("utf8").splitlines()]
    complete = json.loads((out / "complete.json").read_text("utf8"))
    assert (
        hashlib.sha256((out / "adapter/adapter_model.safetensors").read_bytes()).hexdigest()
        == complete["adapter_sha256"]
    )
    model = PeftModel.from_pretrained(load_model(), out / "adapter").eval()
    tok = load_tokenizer()
    summary = {k: {c: Counter() for c in RUBRIC} for k in ["base", "adapter"]}
    with (out / "comparison.jsonl").open("w", encoding="utf8", newline="\n") as f:
        for index, r in enumerate(inputs, 1):
            original = r["inputs"]
            predictions = {}
            for name in ("base", "adapter"):
                with model.disable_adapter() if name == "base" else nullcontext():
                    predictions[name] = answer(model, tok, original)
            with model.disable_adapter():
                scores = grade(model, tok, original, r["reference"], predictions)
            for name, fields in scores.items():
                for k, value in fields.items():
                    summary[name][k][value] += 1
            print(
                json.dumps(dict(**r, **predictions, scores=scores), ensure_ascii=False),
                file=f,
                flush=True,
            )
            print(f"scored {index}/{len(inputs)}", flush=True)
    metrics = dict(
        count=len(inputs),
        frozen_sha256=hashlib.sha256(frozen.read_bytes()).hexdigest(),
        judge="same frozen base model, each output separately; no model label in judge input",
        rubric=RUBRIC,
        decoding=dict(do_sample=False, max_new_tokens=120),
        summary=summary,
        output_checks=output_checks(
            [json.loads(line) for line in (out / "comparison.jsonl").read_text("utf8").splitlines()]
        ),
    )
    (out / "comparison_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), "utf8"
    )
    with (out / "comparison.html").open("w", encoding="utf8") as table:
        print(
            '<!doctype html><html lang="ko"><meta charset="utf-8"><title>가구 상담 전후 비교</title>'
            "<style>body{font:16px/1.55 system-ui;margin:2em}table{border-collapse:collapse;width:100%}"
            "td,th{padding:.6em;border:1px solid #aaa;vertical-align:top;white-space:pre-wrap}</style>"
            "<h1>가구 상담 전후 비교</h1><p>로컬 검증 상담의 원문과 실제 생성 결과입니다.</p>"
            "<table><thead><tr><th>자료</th><th>고객 질문</th><th>판매자 원답</th>"
            "<th>기본 Llama</th><th>학습한 Llama</th></tr></thead><tbody>",
            file=table,
        )
        for line in (out / "comparison.jsonl").read_text("utf8").splitlines():
            row = json.loads(line)
            cells = (
                str(row["source"]),
                row["inputs"]["question"],
                row["reference"],
                row["base"],
                row["adapter"],
            )
            print(
                "<tr>" + "".join("<td>" + escape(value) + "</td>" for value in cells) + "</tr>",
                file=table,
            )
        print("</tbody></table></html>", file=table)
    print(json.dumps(metrics["summary"]))


if __name__ == "__main__":
    main()
