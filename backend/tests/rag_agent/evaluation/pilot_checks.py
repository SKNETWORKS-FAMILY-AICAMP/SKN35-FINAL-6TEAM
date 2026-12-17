"""Evaluate the repository's 40 development questions offline, not the deployment."""

import json
from pathlib import Path

from app.rag.evaluate import QUESTIONS, evaluate


def run():
    cases = [json.loads(s) for s in QUESTIONS.read_text(encoding="utf8").splitlines()]
    results = evaluate()
    by_id = {q["id"]: q for q in results["per_question"]}
    assert len(cases) == len(by_id) == len(results["per_question"]) == 40
    assert {c["id"] for c in cases} == set(by_id)
    hits = {1: 0, 5: 0}
    empty = []
    for case in cases:
        row = by_id[case["id"]]
        keys = row["auto_keys"]
        assert len(keys) <= 5
        gold = case["gold"]
        if not gold:
            empty.append(not keys)
            continue
        rank = next((i for i, k in enumerate(keys, 1) if k in gold), None)
        assert rank == row["first_gold_rank"]["auto"]
        for cutoff in hits:
            hits[cutoff] += int(rank is not None and rank <= cutoff)
    assert len(empty) == 10
    for cutoff, count in hits.items():
        assert count == sum(
            v for k, v in results["counts"]["auto"].items() if k.endswith(f"_hit{cutoff}")
        )
    assert sum(empty) == results["counts"]["auto"]["insufficient_empty"]
    results["summary"] = {
        "total": len(cases),
        "normal": len(cases) - len(empty),
        "hits": hits,
        "insufficient": len(empty),
        "empty": sum(empty),
    }
    return results


if __name__ == "__main__":
    import sys

    report = run()
    Path(sys.argv[1]).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(report["summary"])
