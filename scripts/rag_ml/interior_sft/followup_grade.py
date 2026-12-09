"""Blind identical answers once per turn; tabulate the recorded review against independent API sessions."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[3] / "var/buildwise-interior/llama-sft"
DATA = HERE / "followup-data-v3"
MODELS = ("base", "epoch1", "intent-v2", "followup-v3")
FLAGS = {
    "w": "wrong_or_missing_requested_money",
    "p": "wrong_or_missing_requested_product",
    "x": "wrong_reference",
    "c": "wrong_correction",
    "m": "missing_part",
    "u": "unsupported_price_fee_or_fit",
    "r": "unnecessary_repeat_question",
    "a": "stated_concrete_monetary_amount",
}


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=("blind", "score"))
    p.add_argument("--eval-dir", default="followup-v3-eval")
    args = p.parse_args()
    if Path(args.eval_dir).name != args.eval_dir or args.eval_dir in ("", ".", ".."):
        p.error("--eval-dir takes a directory name")
    results = HERE / args.eval_dir
    cases = json.loads((DATA / "external_holdout.json").read_text("utf8"))["cases"]
    logs = {
        n: {
            r["id"]: r
            for line in (results / f"{n}-sessions.jsonl").read_text("utf8").splitlines()
            if (r := json.loads(line))
        }
        for n in MODELS
    }
    ledger = results / "blind_marks.json"
    if args.action == "score":
        marks = json.loads(ledger.read_text("utf8"))
    aggregate = defaultdict(Counter)
    comparison = {}
    blind = []
    for case in cases:
        ident = case["id"]
        if args.action == "blind" and not all(ident in logs[n] for n in MODELS):
            continue
        session = {n: True for n in MODELS}
        review = []
        for i, t in enumerate(case["turns"]):
            answers = {}
            for n in MODELS:
                step = logs[n][ident]["turns"][i]
                assert (
                    step["question"] == t["question"]
                    and step["http_status"] == 200
                    and step["calls"] > 0
                )
                answers[n] = step["answer"].strip()
            unique = sorted(
                set(answers.values()),
                key=lambda a: hashlib.sha256((ident + str(i) + a).encode()).digest(),
            )
            review.append(dict(**t, answers=unique))
            if args.action != "score":
                continue
            votes = marks[ident][i].split()
            assert len(votes) == len(unique), (ident, i)
            for n, a in answers.items():
                vote = votes[unique.index(a)]
                grade, flags = vote[0], set(vote[1:])
                assert grade in ("Y", "P", "N") and flags <= FLAGS.keys()
                values = aggregate[n]
                values["turns"] += 1
                values[{"Y": "complete", "P": "partial", "N": "failed"}[grade]] += 1
                values[f"turn_{i + 1}_complete"] += grade == "Y"
                if i > 0:
                    values["followup_turns"] += 1
                    values["followup_repeat_question"] += "r" in flags
                for flag in flags:
                    values[FLAGS[flag]] += 1
                expected_money = "money" in t["tags"]
                stated_money = "a" in flags
                if expected_money:
                    values["money_tp" if stated_money else "money_fn"] += 1
                else:
                    values["money_fp" if stated_money else "money_tn"] += 1
                for tag, bad in (
                    ("ref", "x"),
                    ("correction", "c"),
                    ("multi", "m"),
                    ("money", "w"),
                    ("product", "p"),
                ):
                    if tag in t["tags"]:
                        values[tag + "_opportunities"] += 1
                        values[tag + "_satisfied"] += bad not in flags
                session[n] &= grade == "Y" and "u" not in flags
        comparison[ident] = session
        if args.action == "score":
            for n, v in session.items():
                aggregate[n]["sessions"] += 1
                aggregate[n]["fully_resolved_sessions"] += v
        blind.append(dict(id=ident, situation=case["situation"], stock=case["stock"], turns=review))
    if args.action == "blind":
        write(results / "blind_outputs.json", dict(synthetic=True, cases=blind))
    else:
        assert len(cases) == len(marks) == 30
        for m in MODELS:
            assert aggregate[m]["turns"] == 90
        best = max(aggregate[n]["fully_resolved_sessions"] for n in MODELS[:-1])
        v = aggregate[MODELS[-1]]
        passed = (
            v["fully_resolved_sessions"] >= 24
            and v["fully_resolved_sessions"] >= best + 3
            and not v["unsupported_price_fee_or_fit"]
        )
        write(
            results / "metrics.json",
            dict(
                method="blinded per-turn semantic review, model identities decoded after scoring",
                totals=aggregate,
                by_session=comparison,
                acceptance_passed=bool(passed),
            ),
        )
        print(json.dumps(dict(totals=aggregate, acceptance_passed=bool(passed))), flush=True)


if __name__ == "__main__":
    main()
