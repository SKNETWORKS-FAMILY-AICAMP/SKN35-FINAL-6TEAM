"""Choose the approved half-follow-up mix from quality-screened targets, before training."""

import json
from collections import Counter

from followup_data import DEST
from intent_data import digest, readlines, write_lines
from train import write_json


def main():
    path = DEST / "screening.json"
    info = json.loads(path.read_text("utf8"))
    if "quality_passed" in info:
        assert info["train_sha"] == digest(DEST / "train.jsonl")
        print("Already balanced", info["total"])
        return
    rows = readlines(DEST / "train.jsonl")
    audit = readlines(DEST / "audit_rows.jsonl")
    dependent = sum(r["depends_on_history"] for r in rows)
    count = max(0, len(rows) - 2 * dependent, len(rows) - 500)
    pool = [r for r in rows if not r["depends_on_history"] and not r["room_budget"]]
    discarded = set()
    # Preserve coverage of rare source intents and real follow-ups. Prefer reducing old standalone rows.
    for _ in range(count):
        remaining = [r for r in pool if r["id"] not in discarded]
        freq = Counter((r.get("intents") or ["synthetic"])[0] for r in remaining)
        r = min(
            remaining,
            key=lambda r: (
                bool(r["history"]),
                r["source"] == "synthetic",
                -freq[(r.get("intents") or ["synthetic"])[0]],
                r["target_source"] != "local_teacher",
                r["id"],
            ),
        )
        discarded.add(r["id"])
    final = [r for r in rows if r["id"] not in discarded]
    assert 300 <= len(final) <= 500 and sum(r["depends_on_history"] for r in final) * 2 >= len(
        final
    )
    for entry in audit:
        if entry["id"] in discarded:
            entry["passed_as"] = entry["outcome"]
            entry["outcome"] = "balance_independent_turns"
    write_lines(DEST / "train.jsonl", final)
    write_lines(DEST / "audit_rows.jsonl", audit)
    info.update(
        quality_passed=len(rows),
        balanced_out=len(discarded),
        total=len(final),
        groups=len({r["group"] for r in final}),
        with_history=sum(bool(r["history"]) for r in final),
        target_sources=Counter(r["target_source"] for r in final),
        sources=Counter(str(r["source"]) for r in final),
        outcomes=Counter(r["outcome"] for r in audit),
        train_sha=digest(DEST / "train.jsonl"),
        intact_over_1024=sum(
            r["after"] > 1024
            and r["outcome"] in {"seller_original", "local_teacher", "synthetic_verified"}
            for r in audit
        ),
    )
    write_json(path, info)
    print("Final training mix", len(final), dependent, info["target_sources"], flush=True)


if __name__ == "__main__":
    main()
