"""Verify archival recovery, reserve never-trained real conversations, retrieve locally and freeze splits."""

import json
import os
import shutil
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from followup_examples import synthetic_rows
from intent_data import digest, readlines, source_intents, write_lines
from prepare import DATA, OUT, canonical, recover_102, recover_544, rows

DEST = OUT / "followup-data-v3"


def main():
    DEST.mkdir(exist_ok=True)
    if (DEST / "selection.json").exists():
        raise FileExistsError("Selection already frozen")
    inventory = [
        json.loads((DATA / f"aihub_{s}_full_inventory.json").read_text("utf8")) for s in (102, 544)
    ]
    tar_rows = [
        *recover_102(rows("aihub_102_furniture_refs.jsonl"), inventory[0]),
        *recover_544([r for r in rows("qa.jsonl") if r["source_id"] == "aihub-544"], inventory[1]),
    ]
    records = {(r["split"], r["id"]): r for r in tar_rows}
    train, val = (readlines(OUT / f"{m}.jsonl") for m in ("train", "validation"))
    for r in train + val:
        restored = records[r["split"], r["id"]]
        assert all(
            restored[k] == r[k] for k in ("question", "answer", "history", "group", "source")
        )
    prior = OUT / "intent-data-v2"
    prior_train = readlines(prior / "train.jsonl")
    used = set(json.loads((OUT / "token_audit.json").read_text("utf8"))["trained_candidate_ids"])
    seen_groups = {r["group"] for r in train if r["id"] in used} | {
        r["group"] for r in readlines(prior / "candidates.jsonl")
    }
    examined = {
        r["group"] for f in (OUT / "heldout.jsonl", prior / "heldout.jsonl") for r in readlines(f)
    }
    protected = {
        r["group"] for r in train + val if r["history"] and r["group"] not in seen_groups | examined
    }
    old_train = [r for r in train if r["id"] in used] + prior_train
    texts = {
        canonical(m["content"]) for r in old_train for m in r["history"] if m["role"] == "user"
    }
    texts.update(canonical(r["question"]) for r in old_train)
    lookup = defaultdict(set)
    for q in texts:
        for i in range(len(q) - 2):
            lookup[q[i : i + 3]].add(q)

    def near(q):
        c = canonical(q)
        return c in texts or any(
            2 * min(len(v), len(c)) >= 0.9 * (len(v) + len(c))
            and SequenceMatcher(None, c, v, autojunk=False).ratio() >= 0.9
            for v in set().union(*(lookup.get(c[i : i + 3], set()) for i in range(len(c) - 2)))
        )

    unopened = []
    for r in sorted(
        train + val, key=lambda r: (r["split"] != "Validation", len(str(r["history"])), r["id"])
    ):
        if (
            r["history"]
            and r["group"] in protected
            and not near(r["question"])
            and r["group"] not in {v["group"] for v in unopened}
        ):
            unopened.append(r)
    assert len(unopened) >= 2
    dev, held = unopened[::4], [r for i, r in enumerate(unopened) if i % 4]
    freeze = Path(__file__).with_name("followup_holdout.json")
    shutil.copyfile(freeze, DEST / "external_holdout.json")
    cases = json.loads(freeze.read_text("utf8"))["cases"]
    assert len({c["id"] for c in cases}) == 30 and all(3 <= len(c["turns"]) <= 5 for c in cases)
    seal = {canonical(t["question"]) for c in cases for t in c["turns"]}
    seal.update(canonical(r["question"]) for r in unopened)
    seal.update(canonical(r["question"]) for r in val)

    def clean(r):
        return r["group"] not in protected and all(
            canonical(q) not in seal
            for q in [r["question"], *(m["content"] for m in r["history"] if m["role"] == "user")]
        )

    labels = source_intents()
    for r in dev + held:
        r["intents"] = labels[r["id"]] if r["source"] == 102 else ["544/미분류"]
    known = [r for r in prior_train if clean(r)]
    single = [r for r in known if not r["history"]]
    single.sort(key=lambda r: r["id"])
    previously = [*single[:94], *(r for r in known if r["history"])]
    done = {r["id"] for r in previously}
    candidates = [r for r in train if r["history"] and clean(r) and r["id"] not in done]
    groups = Counter()
    real = []
    for r in sorted(candidates, key=lambda r: (not r["room_budget"], r["id"])):
        if groups[r["group"]] >= 3:
            continue
        groups[r["group"]] += 1
        r["intents"] = labels[r["id"]] if r["source"] == 102 else ["544/미분류"]
        real.append(r)
        if len(real) == 300:
            break
    syn = list(synthetic_rows())
    assert all(clean(r) for r in syn)
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1")
    from app.domains.interior.consultation.retrieval import index_fingerprint, open_retriever

    with open_retriever() as retriever:
        assert retriever.mode == "hybrid"
        cache = {}
        for r in [*dev, *held, *real, *syn]:
            q = r["question"]
            if q not in cache:
                cards = retriever.search(q, limit=1)
                cache[q] = [
                    dict(
                        id=0,
                        source=c.sources[0]["title"],
                        scope=c.sources[0].get("role", c.title),
                        fact=c.text,
                    )
                    for c in cards
                    if c.sources
                ]
            r["documents"] = cache[q]
    write_lines(DEST / "previously_screened.jsonl", previously)
    write_lines(DEST / "new_candidates.jsonl", real)
    write_lines(DEST / "synthetic_train.jsonl", syn)
    write_lines(DEST / "dev.jsonl", dev)
    write_lines(DEST / "heldout.jsonl", held)
    protected_ids = {r["group"] for r in dev + held}
    assert not protected_ids & (
        {r["group"] for r in previously + real + syn} | seen_groups | examined
    )
    report = dict(
        raw=len(tar_rows),
        original_retained=len(train) + len(val),
        prior=len(previously),
        new_candidates=len(real),
        synthetic=len(syn),
        dev_groups=len(dev),
        fresh_real_test_groups=len(held),
        test_sources=dict(Counter(r["split"] for r in held)),
        restored_room_budget_groups=len({r["group"] for r in tar_rows if r["room_budget"]}),
        index=index_fingerprint(),
        files={f.name: digest(f) for f in DEST.iterdir() if f.is_file()},
    )
    (DEST / "selection.json").write_text(json.dumps(report, indent=2), "utf8")
    print({k: v for k, v in report.items() if k not in ("files", "index")}, flush=True)


if __name__ == "__main__":
    main()
