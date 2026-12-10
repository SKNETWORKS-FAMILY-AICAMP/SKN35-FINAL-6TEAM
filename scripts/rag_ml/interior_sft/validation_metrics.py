"""Compare a finished adapter to its frozen base on local validation answers."""

import argparse
import hashlib
import json
import math
import re
from collections import Counter
from contextlib import nullcontext
from decimal import Decimal
from html import escape

from peft import PeftModel
from runtime import REV, ROOT, encode_prompt, load_model, load_tokenizer, messages, prefill, torch


def rates(count):
    tp, fp, fn, tn = (count[k] for k in ("TP", "FP", "FN", "TN"))

    def ratio(a, b):
        return a / b if b else None

    return {
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "specificity": ratio(tn, tn + fp),
        "accuracy": ratio(tp + tn, tp + fp + fn + tn),
    }


def examples(tokenizer, rows):
    samples = []
    for row in rows:
        context = messages(row["history"], row["question"])
        prefix = encode_prompt(tokenizer, context)
        full = tokenizer.apply_chat_template(
            [*context, {"role": "assistant", "content": row["answer"]}]
        )
        assert full[: len(prefix)] == prefix and full[-1] == tokenizer.eos_token_id
        assert tokenizer.eos_token_id not in full[len(prefix) : -1]
        samples.append((full, len(prefix)))
    return sorted(samples, key=lambda item: len(item[0]))


def count_tokens(count, logits, targets, stop_ids):
    scores = logits.reshape(-1, logits.shape[-1]).float()
    gold = targets.reshape(-1)
    top = scores.topk(5).indices
    exact = scores.argmax(-1)
    # argmax is the same decision rule as the live local greedy decoder (including ties).
    predicted_stop = torch.isin(exact, stop_ids)
    gold_stop = torch.isin(gold, stop_ids)
    count.update(
        {
            "tokens": gold.numel(),
            "sum_nll": torch.nn.functional.cross_entropy(scores, gold, reduction="sum").item(),
            "top1": (exact == gold).sum().item(),
            "top5": (top == gold.unsqueeze(-1)).any(-1).sum().item(),
            "TP": (gold_stop & predicted_stop).sum().item(),
            "FP": (~gold_stop & predicted_stop).sum().item(),
            "FN": (gold_stop & ~predicted_stop).sum().item(),
            "TN": (~gold_stop & ~predicted_stop).sum().item(),
        }
    )


def score_batch(model, batch, count, stops):
    # Left-pad inputs and align all answer targets to the rightmost logit.
    width = max(len(full) - 1 for full, _ in batch)
    n_targets = max(len(full) - prefix for full, prefix in batch)
    inputs = torch.zeros((len(batch), width), dtype=torch.long, device="cuda")
    mask = torch.zeros_like(inputs)
    labels = torch.full((len(batch), n_targets), -100, device="cuda")
    for i, (full, prefix) in enumerate(batch):
        ids = torch.tensor(full, device="cuda")
        inputs[i, width - len(full) + 1 :] = ids[:-1]
        mask[i, width - len(full) + 1 :] = 1
        labels[i, n_targets - len(full) + prefix :] = ids[prefix:]
    pos = (mask.cumsum(-1) - 1).clamp_min(0)
    logits = model(
        input_ids=inputs,
        attention_mask=mask,
        position_ids=pos,
        use_cache=False,
        logits_to_keep=n_targets,
    ).logits
    real = labels != -100
    count_tokens(count, logits[real], labels[real], stops)


@torch.inference_mode()
def score(model, samples):
    stop_ids = model.generation_config.eos_token_id
    stops = torch.tensor(stop_ids if isinstance(stop_ids, list) else [stop_ids], device="cuda")
    count = Counter()
    i = 0
    while i < len(samples):
        full, prefix = samples[i]
        if len(full) <= 512:
            end = i + 1
            while end < min(i + 4, len(samples)) and (end - i + 1) * len(samples[end][0]) <= 640:
                end += 1
            score_batch(model, samples[i:end], count, stops)
            i = end
        else:
            # Retain the complete long history with the same CUDA-only cache used by the API.
            ids = torch.tensor([full], device="cuda")
            _, cache, positions = prefill(model, ids[:, : prefix - 1], extra=len(full) - prefix)
            for start in range(prefix - 1, len(full) - 1, 48):
                end = min(start + 48, len(full) - 1)
                logits = model(
                    input_ids=ids[:, start:end],
                    cache_position=positions[start:end],
                    past_key_values=cache,
                    use_cache=True,
                ).logits
                count_tokens(count, logits, ids[:, start + 1 : end + 1], stops)
            del cache, logits
            i += 1
        if i % 100 < 4:
            print(f"{i}/{len(samples)}", flush=True)
    n = count["tokens"]
    assert n == sum(len(full) - prefix for full, prefix in samples)
    assert count["TP"] + count["FN"] == len(samples)
    assert sum(count[k] for k in ("TP", "FP", "FN", "TN")) == n
    loss = count["sum_nll"] / n
    return {
        **count,
        "loss": loss,
        "perplexity": math.exp(loss),
        "token_accuracy": count["top1"] / n,
        "top5_accuracy": count["top5"] / n,
        "stop_metrics": rates(count),
    }


def prices(rows, name):
    # Same explicit numeric-won notation used in the first experiment's output check.
    pattern = re.compile(r"(?<![\d.,])([0-9]+(?:,[0-9]{3})*(?:\.\d+)?)\s*(만|천|백)?\s*원")

    def amounts(text):
        return {
            Decimal(n.replace(",", "")) * {"만": 10000, "천": 1000, "백": 100, "": 1}[u]
            for n, u in pattern.findall(text)
        }

    count = dict.fromkeys(("TP", "FP", "FN", "TN"), 0)
    all_amounts_correct = 0
    exact = dict.fromkeys(("TP", "FP", "FN"), 0)
    for row in rows:
        gold, predicted = amounts(row["reference"]), amounts(row[name])
        count[("T" if bool(gold) == bool(predicted) else "F") + ("P" if predicted else "N")] += 1
        all_amounts_correct += bool(gold and gold == predicted)
        exact["TP"] += len(gold & predicted)
        exact["FP"] += len(predicted - gold)
        exact["FN"] += len(gold - predicted)
    return {
        **count,
        **rates(count),
        "all_amounts_correct": all_amounts_correct,
        "amount_values": exact,
    }


def html_report(report):
    a, b = (report["validation"][k] for k in ("base", "adapter"))
    x, y = (report["price_mentions"][k] for k in ("base", "adapter"))
    checks = report["dialogue"]

    def table(title, rows):
        body = "".join(
            "<tr>" + "".join("<td>" + escape(str(v)) + "</td>" for v in row) + "</tr>"
            for row in rows
        )
        return f"<h2>{escape(title)}</h2><table><thead><tr><th>지표</th><th>기본 Llama</th><th>QLoRA</th></tr></thead><tbody>{body}</tbody></table>"

    def pct(n):
        return "계산 불가" if n is None else f"{100 * n:.2f}%"

    def binary(a, b):
        return [(k, a[k], b[k]) for k in ("TP", "FP", "FN", "TN")] + [
            (label, pct(a[key]), pct(b[key]))
            for key, label in (
                ("precision", "정밀도"),
                ("recall", "재현율"),
                ("f1", "F1"),
                ("specificity", "특이도"),
                ("accuracy", "정확도"),
            )
        ]

    return "".join(
        [
            '<!doctype html><html lang="ko"><meta charset="utf-8"><title>가구 상담 모델 성능 비교</title>'
            "<style>body{font:16px/1.6 system-ui;max-width:56rem;margin:2rem auto;padding:0 1rem;color:#173138}"
            "table{width:100%;border-collapse:collapse}td,th{padding:5px 12px;text-align:right;border-bottom:1px solid #c7d4d4}"
            "td:first-child,th:first-child{text-align:left}th{background:#e8f1f1}h2{margin-top:2rem}</style>"
            "<h1>가구 상담 모델 성능 비교</h1>",
            f"<p>검증 {report['examples']}문답, 판매자 답변과 종료 표시 {a['tokens']:,}토큰. 두 모델에 같은 이전 대화와 정답의 앞부분을 주고 다음 토큰을 예측했다. 질문과 패딩은 채점에서 제외했다. 이 측정에는 검색 문서를 추가하지 않았다.</p>",
            table(
                "검증 문답의 다음 토큰 예측",
                [
                    ("검증 교차엔트로피 ↓", f"{a['loss']:.4f}", f"{b['loss']:.4f}"),
                    ("Perplexity ↓", f"{a['perplexity']:.3f}", f"{b['perplexity']:.3f}"),
                    ("Top-1 정확도 ↑", pct(a["token_accuracy"]), pct(b["token_accuracy"])),
                    ("Top-5 정확도 ↑", pct(a["top5_accuracy"]), pct(b["top5_accuracy"])),
                ],
            ),
            table("답변 종료 예측", binary({**a, **a["stop_metrics"]}, {**b, **b["stop_metrics"]})),
            "<p>양성은 실제 판매자 답변이 끝나는 다음 토큰이다. FP는 조기 종료, FN은 종료 지점 누락이다. TN은 답변 중간에서 모델도 계속 쓴 횟수다.</p>",
            table(
                f"검색을 포함한 실제 생성 {report['generation_examples']}문항 · 숫자 원화 금액 언급",
                [
                    *binary(x, y),
                    (
                        "원답에 금액이 있는 문항에서 금액 집합 정확 일치",
                        f"{x['all_amounts_correct']}/{x['TP'] + x['FN']}",
                        f"{y['all_amounts_correct']}/{y['TP'] + y['FN']}",
                    ),
                ],
            ),
            "<p>양성은 원답에 숫자와 원화 단위로 쓴 금액이 있는 문항이다. 예측 금액이 달라도 언급 여부는 TP일 수 있다.</p>",
            table(
                "실제 생성 답변의 금액 값 일치",
                [
                    (label, x["amount_values"][k], y["amount_values"][k])
                    for k, label in (
                        ("TP", "문항별 금액이 같은 경우 (TP)"),
                        ("FP", "모델만 말한 금액 (FP)"),
                        ("FN", "모델이 놓친 원답 금액 (FN)"),
                    )
                ],
            ),
            "<p>금액을 원 단위로 환산하고 한 문항에서 같은 금액은 한 번 센다. 가능한 모든 금액의 목록을 정하지 않았으므로 TN은 집계하지 않는다.</p>",
            table(
                f"같은 생성 답변 {report['generation_examples']}건의 상담 품질",
                [
                    (label, checks["base"][key], checks["adapter"][key])
                    for key, label in [
                        ("facts", "핵심 사실 일치 · 로컬 모델 자동 판정"),
                        ("conditions", "조건 유지 · 로컬 모델 자동 판정"),
                        ("new_amount", "입력에 없는 숫자 원화 금액이 나온 문항"),
                        ("length", "답변 길이 중앙값(자)"),
                    ]
                ],
            ),
            "<p>생성 비교에 사용한 문항은 전체 검증 문답에서 뽑았다. 핵심 사실과 조건 유지는 로컬 모델이 자동으로 판정했다.</p></html>",
        ]
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", default="epoch1")
    out = ROOT / parser.parse_args().run
    cfg = json.loads((out / "run.json").read_text("utf8"))
    complete = json.loads((out / "complete.json").read_text("utf8"))
    validation = ROOT / "validation.jsonl"
    expected = next(r["sha256"] for r in cfg["input_sha256"] if r["file"] == validation.name)
    assert (
        cfg["revision"] == REV and hashlib.sha256(validation.read_bytes()).hexdigest() == expected
    )
    assert (
        hashlib.sha256((out / "adapter/adapter_model.safetensors").read_bytes()).hexdigest()
        == complete["adapter_sha256"]
    )
    rows = [json.loads(line) for line in validation.read_text("utf8").splitlines()]
    generated = [
        json.loads(line) for line in (out / "comparison.jsonl").read_text("utf8").splitlines()
    ]
    assert {r["id"] for r in generated} <= {r["id"] for r in rows}
    prior = json.loads((out / "comparison_metrics.json").read_text("utf8"))
    tok = load_tokenizer()
    samples = examples(tok, rows)
    model = PeftModel.from_pretrained(load_model(), out / "adapter", is_trainable=False).eval()
    report = {
        "examples": len(rows),
        "generation_examples": len(generated),
        "validation": {},
        "price_mentions": {},
        "dialogue": {},
    }
    for name in ("base", "adapter"):
        print("Scoring", name, flush=True)
        with model.disable_adapter() if name == "base" else nullcontext():
            report["validation"][name] = score(model, samples)
        report["price_mentions"][name] = prices(generated, name)
        s = prior["summary"][name]
        c = prior["output_checks"][name]
        report["dialogue"][name] = {
            "facts": s["core_facts"].get("Y", 0),
            "conditions": s["respects_conditions"].get("Y", 0),
            "new_amount": len(c["new_explicit_won_amount_rows"]),
            "length": c["median_answer_chars"],
        }
    (out / "validation_metrics.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), "utf8"
    )
    (out / "성능비교표.html").write_text(html_report(report), "utf8")
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
