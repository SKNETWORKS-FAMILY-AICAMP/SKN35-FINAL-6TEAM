"""Select independent AI Hub conversations by original intent and freeze local BGE evidence."""

import argparse
import csv
import hashlib
import io
import json
import os
import tarfile
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from prepare import DATA, OUT, canonical, rows


def readlines(path):
    return [json.loads(line) for line in path.read_text("utf8").splitlines()]


def write_lines(path, records):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf8", newline="\n") as stream:
        for record in records:
            print(json.dumps(record, ensure_ascii=False), file=stream)
    tmp.replace(path)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_intents():
    inventory = json.loads((DATA / "aihub_102_full_inventory.json").read_text("utf8"))
    archive = DATA / "source_files/aihub_102_all.tar"
    assert digest(archive) == inventory["archive_sha256"]
    assert digest(DATA / "aihub_102_furniture_refs.jsonl") == inventory["refs_sha256"]
    locations = defaultdict(list)
    for r in rows("aihub_102_furniture_refs.jsonl"):
        start, end = r["turns"][:2]
        for offset, idx in enumerate(r["csv_rows"][: end - start + 1]):
            locations[r["source_split"], r["csv"], idx].append(
                (r["pair_sha256"], r["qa_id"], r["conversation_id"], start + offset)
            )
    labels = defaultdict(list)
    matched = 0
    with tarfile.open(archive) as tar:
        for member in tar:
            split = "Training" if "/1.Training/" in member.name else "Validation"
            with zipfile.ZipFile(io.BytesIO(tar.extractfile(member).read())) as z:
                for name in z.namelist():
                    if not name.endswith(".csv"):
                        continue
                    with z.open(name) as stream:
                        for row in csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig")):
                            for rid, qa, conversation, turn in locations.get(
                                (split, name, int(row["IDX"])), ()
                            ):
                                assert (row["QA번호"], row["상담번호"]) == (qa, conversation)
                                assert int(row["상담내순번"]) == turn
                                assert row["발화자"].strip() == "c" and row["QA여부"].strip() == "q"
                                labels[rid].append(row["인텐트"].strip())
                                matched += 1
    assert matched == sum(map(len, locations.values()))
    return labels


def choose(rows, labels, *, maximum, per_label, blocked, validation=False):
    buckets = defaultdict(list)
    for row in rows:
        # 544 does not have the equivalent verified utterance-level annotation.
        tags = list(dict.fromkeys(labels[row["id"]])) if row["source"] == 102 else ["544/미분류"]
        assert all(tags)
        if row["group"] not in blocked:
            buckets[tags[0]].append({**row, "intents": tags})
    order = sorted(buckets, key=lambda k: (-len(buckets[k]), k))
    if validation:
        order = [k for k in order if len(buckets[k]) >= 2]
    for values in buckets.values():
        values.sort(key=lambda r: (not r["room_budget"], not bool(r["history"]), r["id"]))
    used = set(blocked)
    selected = []
    for round_no in range(max(per_label, 40)):
        for label in order:
            cap = 40 if label == "544/미분류" and not validation else per_label
            if round_no >= cap:
                continue
            row = next((r for r in buckets[label] if r["group"] not in used), None)
            if row:
                selected.append(row)
                used.add(row["group"])
                if len(selected) == maximum:
                    return selected
    return selected


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", default="intent-data-v2")
    dest = OUT / p.parse_args().data
    dest.mkdir(exist_ok=False)
    audit = json.loads((OUT / "audit.json").read_text("utf8"))
    for name in ("train.jsonl", "validation.jsonl", "heldout.jsonl"):
        assert digest(OUT / name) == audit["files"][name]
    train, val, old = (readlines(OUT / f"{s}.jsonl") for s in ("train", "validation", "heldout"))
    assert not ({r["group"] for r in train} & {r["group"] for r in val})
    synthetic = Path(__file__).with_name("intent_holdout.json")
    cases = json.loads(synthetic.read_text("utf8"))["cases"]
    queries = {canonical(r["question"]) for r in train + val}
    assert all(canonical(c["inputs"]["question"]) not in queries for c in cases)
    labels = source_intents()
    held = choose(
        val, labels, maximum=20, per_label=2, blocked={r["group"] for r in old}, validation=True
    )
    candidates = choose(train, labels, maximum=384, per_label=15, blocked=set())
    assert len(held) == 20 and len({r["group"] for r in held}) == len(held)
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1")
    from app.domains.interior.consultation.retrieval import index_fingerprint, open_retriever

    # Retrieve from the customer side only. Neither seller answer nor intent goes in the search.
    with open_retriever() as retriever:
        assert retriever.mode == "hybrid"
        for name, records in (("heldout", held), ("candidates", candidates)):
            for i, row in enumerate(records):
                cards = retriever.search(row["question"], limit=2)
                row["documents"] = [
                    dict(
                        id=j,
                        source=c.sources[0]["title"],
                        fact=c.text,
                        scope=c.sources[0].get("role", c.title),
                    )
                    for j, c in enumerate(cards)
                    if c.sources
                ]
                if (i + 1) % 50 == 0:
                    print(name, i + 1, "/", len(records), flush=True)
            write_lines(dest / f"{name}.jsonl", records)
    (dest / "external_holdout.json").write_bytes(synthetic.read_bytes())
    report = dict(
        candidates=len(candidates),
        heldout=len(held),
        source_counts=dict(Counter(r["source"] for r in candidates)),
        intent_counts=dict(Counter(r["intents"][0] for r in candidates)),
        search_index=index_fingerprint(),
        synthetic=digest(synthetic),
        heldout_sha256=digest(dest / "heldout.jsonl"),
        candidates_sha256=digest(dest / "candidates.jsonl"),
    )
    (dest / "selection.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf8")
    print(
        "Selected",
        report["candidates"],
        "training candidates and",
        len(held),
        "fresh held-out cases.",
    )


if __name__ == "__main__":
    main()
