"""Paired, local evaluation with the same deployed prompt and decoding for all three weights."""

import argparse
import json
import random
from collections import Counter, defaultdict
from contextlib import nullcontext

from intent_data import digest, readlines, write_lines
from intent_screen import decisions, payload
from peft import PeftModel
from runtime import REV, ROOT, load_model, load_tokenizer
from serve import answer
from train import write_json

NAMES = ("base", "epoch1", "candidate")


def activate(model, name):
    if name == "base":
        return model.disable_adapter()
    model.set_adapter(name)
    return nullcontext()


def verify_adapter(run):
    cfg = json.loads((run / "run.json").read_text("utf8"))
    done = json.loads((run / "complete.json").read_text("utf8"))
    assert cfg["revision"] == REV
    assert digest(run / "adapter/adapter_model.safetensors") == done["adapter_sha256"]
    return cfg


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run", default="intent-v2")
    out = ROOT / p.parse_args().run
    cfg = verify_adapter(out)
    verify_adapter(ROOT / "epoch1")
    data = ROOT / cfg["intent_data"]
    for src in cfg["input_sha256"]:
        assert digest(data / src["file"]) == src["sha256"]
    rows = readlines(data / "heldout.jsonl")
    notes = {r["id"]: r["criterion"] for r in readlines(data / "criteria.jsonl")}
    train = readlines(data / "train.jsonl")
    assert not {r["group"] for r in train} & {r["group"] for r in rows}
    assert set(notes) == {r["id"] for r in rows}
    synthetic = json.loads((data / "external_holdout.json").read_text("utf8"))
    assert synthetic["synthetic"]
    model = PeftModel.from_pretrained(load_model(), ROOT / "epoch1/adapter", adapter_name="epoch1")
    model.load_adapter(out / "adapter", adapter_name="candidate")
    model.eval()
    tok = load_tokenizer()
    totals = defaultdict(Counter)
    by_intent = defaultdict(Counter)
    results = []
    control_accepted = 0
    for i, row in enumerate(rows, 1):
        x = payload(row)
        rubric = dict(intent=row["intents"], criterion=notes[row["id"]], reference=row["answer"])
        reply, scores = {}, {}
        for name in NAMES:
            with activate(model, name):
                reply[name] = answer(model, tok, x)
            with activate(model, "base"):
                scores[name] = decisions(model, tok, x, reply[name], **rubric)
            totals[name].update(scores[name])
            by_intent[row["intents"][0]][name] += int(scores[name]["resolved"])
        by_intent[row["intents"][0]]["count"] += 1
        with activate(model, "base"):
            control_accepted += decisions(model, tok, x, "네, 문의해 주셔서 감사합니다.", **rubric)[
                "resolved"
            ]
        results.append(dict(id=row["id"], inputs=x, **rubric, reply=reply, scores=scores))
        print("paired", i, "/", len(rows), flush=True)
    write_lines(out / "intent_comparison.jsonl", results)
    paired = {}
    for name in ("base", "epoch1"):
        cells = Counter()
        for row in results:
            old, new = (row["scores"][n]["resolved"] for n in (name, "candidate"))
            cells["both" if old and new else "gained" if new else "lost" if old else "neither"] += 1
        paired[name] = cells
    write_json(
        out / "intent_metrics.json",
        dict(
            examples=len(rows),
            distinct_groups=len({r["group"] for r in rows}),
            totals=totals,
            by_intent=by_intent,
            paired=paired,
            generic_reply_control_accepted=control_accepted,
            judge="frozen local base; automatic, seller answer is secondary to available evidence",
        ),
    )
    blind, key = [], {}
    rng = random.Random(657263)
    for case in synthetic["cases"]:
        names = list(NAMES)
        rng.shuffle(names)
        reply = {}
        key[case["id"]] = dict(zip("ABC", names, strict=True))
        for letter, name in key[case["id"]].items():
            with activate(model, name):
                reply[letter] = answer(model, tok, case["inputs"])
        blind.append({**case, "outputs": reply})
    write_json(out / "synthetic_blind.json", dict(synthetic=True, cases=blind))
    write_json(out / "synthetic_key.json", key)
    print("Paired success counts:", {k: v["resolved"] for k, v in totals.items()}, flush=True)
    # The fresh real groups are single-turn. Report previously examined real follow-ups separately.
    previous = ROOT / "epoch1"
    frozen = readlines(ROOT / "evaluation_inputs.jsonl")
    old_metrics = json.loads((previous / "comparison_metrics.json").read_text("utf8"))
    assert digest(ROOT / "evaluation_inputs.jsonl") == old_metrics["frozen_sha256"]
    old_outputs = {r["id"]: r for r in readlines(previous / "comparison.jsonl")}
    followups = []
    counts = defaultdict(Counter)
    for row in frozen:
        x = row["inputs"]
        if not x["history"]:
            continue
        original = old_outputs[row["id"]]
        assert x == original["inputs"] and row["reference"] == original["reference"]
        with activate(model, "candidate"):
            new = answer(model, tok, x)
        replies = dict(base=original["base"], epoch1=original["adapter"], candidate=new)
        with activate(model, "base"):
            scores = {
                n: decisions(model, tok, x, value, intent=[], reference=row["reference"])
                for n, value in replies.items()
            }
        for n, checks in scores.items():
            counts[n].update(checks)
        followups.append(
            dict(id=row["id"], inputs=x, reference=row["reference"], replies=replies, scores=scores)
        )
    write_lines(out / "previous_followups.jsonl", followups)
    write_json(out / "previous_followup_metrics.json", dict(examples=len(followups), totals=counts))


if __name__ == "__main__":
    main()
