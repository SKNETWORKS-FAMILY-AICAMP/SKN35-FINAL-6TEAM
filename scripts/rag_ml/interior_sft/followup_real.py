"""Paired, fixed-input evaluation on local real conversations; emit only aggregate scores to stdout."""

import json
from collections import Counter, defaultdict
from html import escape

from followup_data import DEST
from followup_screen import judge_input
from intent_compare import activate, verify_adapter
from intent_data import digest, readlines
from intent_screen import decisions, payload
from peft import PeftModel
from runtime import ROOT, load_model, load_tokenizer
from serve import answer
from train import write_json


def append(path, data):
    with path.open("a", encoding="utf8") as f:
        print(json.dumps(data, ensure_ascii=False), file=f, flush=True)


def main():
    out = ROOT / "followup-v3"
    cfg = verify_adapter(out)
    for f in cfg["input_sha256"]:
        assert digest(DEST / f["file"]) == f["sha256"]
    names = ("base", "epoch1", "intent-v2", "followup-v3")
    for n in names[1:]:
        verify_adapter(ROOT / n)
    model = PeftModel.from_pretrained(load_model(), ROOT / "epoch1/adapter", adapter_name="epoch1")
    for n in names[2:]:
        model.load_adapter(ROOT / n / "adapter", adapter_name=n)
    model.eval()
    tok = load_tokenizer()
    notes = {r["id"]: r["criterion"] for r in readlines(DEST / "criteria.jsonl")}
    path = out / "real_comparison.jsonl"
    done = {r["id"] for r in readlines(path)} if path.exists() else set()
    for split in ("dev", "heldout"):
        for r in readlines(DEST / f"{split}.jsonl"):
            if r["id"] in done:
                continue
            x = payload(r)
            replies = {}
            scores = {}
            for n in names:
                with activate(model, n):
                    replies[n] = answer(model, tok, x)
                with activate(model, "base"):
                    scores[n] = decisions(
                        model,
                        tok,
                        judge_input(r),
                        replies[n],
                        intent=r["intents"],
                        reference=r["answer"],
                        criterion=notes[r["id"]],
                    )
            append(
                path,
                dict(
                    id=r["id"],
                    group=r["group"],
                    source=r["source"],
                    split=split,
                    inputs=x,
                    reference=r["answer"],
                    criterion=notes[r["id"]],
                    replies=replies,
                    scores=scores,
                ),
            )
            done.add(r["id"])
            print("controlled real cases:", len(done), flush=True)
    # Prior runs used a different (uncompressed) grader prompt. Reuse those paired scores exactly.
    for r in readlines(ROOT / "intent-v2/previous_followups.jsonl"):
        if r["id"] in done:
            continue
        x = r["inputs"]
        with activate(model, "followup-v3"):
            new = answer(model, tok, x)
        with activate(model, "base"):
            score = decisions(model, tok, x, new, intent=[], reference=r["reference"])
        replies, scores = dict(r["replies"]), dict(r["scores"])
        replies["intent-v2"] = replies.pop("candidate")
        scores["intent-v2"] = scores.pop("candidate")
        replies["followup-v3"], scores["followup-v3"] = new, score
        append(
            path,
            dict(
                id=r["id"],
                split="known_regression",
                inputs=x,
                reference=r["reference"],
                replies=replies,
                scores=scores,
            ),
        )
        print("controlled regression case", flush=True)
    summary = defaultdict(lambda: defaultdict(Counter))
    rows = readlines(path)
    for r in rows:
        for n, v in r["scores"].items():
            summary[r["split"]][n].update(dict(**v, cases=1))
    write_json(out / "real_metrics.json", summary)
    labels = {"heldout": "미사용 최종 평가", "dev": "개발 검증", "known_regression": "기존 회귀"}
    with (out / "실제상담_답변비교.html").open("w", encoding="utf8") as table:
        print(
            '<!doctype html><html lang="ko"><meta charset="utf-8"><title>실제 가구 상담 비교</title>'
            "<style>body{font:16px/1.55 system-ui;margin:1.5rem}table{border-collapse:collapse}"
            "td,th{border:1px solid #aaa;padding:.6rem;vertical-align:top;white-space:pre-wrap}"
            "th{background:#e6edf3}small{display:block;color:#354968}</style>"
            "<h1>실제 가구 후속 상담 답변 비교</h1>"
            "<p>로컬 열람용. 동일 질문과 이력으로 생성한 답변이며, 해결 여부는 로컬 자동 판정이다.</p>",
            file=table,
        )
        for split, label in labels.items():
            print(
                f"<h2>{label}</h2><table><thead><tr><th>고객 질문과 선행 대화</th><th>판매자 원답</th>",
                file=table,
            )
            for n in names:
                print(f"<th>{n}</th>", file=table)
            print("</tr></thead><tbody>", file=table)
            for r in (row for row in rows if row["split"] == split):
                x = r["inputs"]
                history = "\n".join(f"{m['role']}　{m['content']}" for m in x["history"])
                print(
                    f"<tr><td>{escape(x['question'])}<details><summary>선행 대화</summary>"
                    f"{escape(history)}</details></td><td>{escape(r['reference'])}</td>",
                    file=table,
                )
                for n in names:
                    verdict = "해결" if r["scores"][n]["resolved"] else "미해결"
                    print(f"<td>{escape(r['replies'][n])}<small>{verdict}</small></td>", file=table)
                print("</tr>", file=table)
            print("</tbody></table>", file=table)
        print("</html>", file=table)
    print("real aggregate", json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
