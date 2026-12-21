"""Build the local PC intent V2 splits without model loading or changes to V1."""

import argparse
import json
import random
import re
from collections import Counter, defaultdict

from prepare import clean
from run import DATA, INTENTS, SPLITS, check, digest, dumps, valid
from scenarios import example
from scenarios_v2 import QUOTAS, proposals
from validation_v2 import validation_plans

OUTPUT = DATA.with_name("intent-v2")
SEED = "pc-intent-v2"
SIMILARITY = 0.82


class InputIndex:
    """Compare full customer requests without providing any held-out labels to training."""

    def __init__(self):
        self.lengths = []
        self.postings = defaultdict(list)
        self.shapes = set()
        self.held_out = set()

    def insert(self, row, *, reference=False, held_out=False):
        turns = [clean(t) for t in row["turns"][::2]]
        text = "".join(turns)
        text = re.sub(
            r"[일이삼사오육칠팔구십백천]+만(?:원)?|\d+만(?:원)?|\d+원", "0원", text
        )
        shape = re.sub(r"\d+", "0", text)
        grams = {shape[i : i + 3] for i in range(len(shape) - 2)}
        if not reference:
            if shape in self.shapes or self.held_out.intersection(turns):
                return False
            hits = Counter(i for gram in grams for i in self.postings.get(gram, ()))
            if any(
                2 * n >= SIMILARITY * (len(grams) + self.lengths[i])
                for i, n in hits.items()
            ):
                return False
        if held_out:
            self.held_out.update(turns)
        self.shapes.add(shape)
        for gram in grams:
            self.postings[gram].append(len(self.lengths))
        self.lengths.append(len(grams))
        return True


def new_plans(original):
    index = InputIndex()
    for split, rows in original.items():
        for row in rows:
            index.insert(row, reference=True, held_out=split != "train")
    dev = list(validation_plans())
    if len(dev) != 100 or {r["target"]["intent"] for r in dev} != INTENTS:
        raise ValueError("새 Plan 검증은 14개 의도를 포함한 100건이어야 합니다.")
    train_turns = {clean(t) for r in original["train"] for t in r["turns"][::2]}
    for row in dev:
        if any(clean(t) in train_turns for t in row["turns"][::2]) or not index.insert(
            row, held_out=True
        ):
            raise ValueError(f"검증 입력 중복 또는 유사도 초과 {row['group']}")

    # Draw fresh amounts, components and workloads for each candidate.
    rng = random.Random(SEED)
    added = []
    counts = Counter()
    for _ in range(10 * sum(QUOTAS.values())):
        topic, turns, fields = rng.choice(list(proposals(rng)))
        if counts[topic] == QUOTAS[topic]:
            continue
        group = f"pc2-{topic}-{counts[topic] + 1:03}"
        row = example("synthetic", group, list(turns), **fields)
        if not valid(row["target"], "plan"):
            raise ValueError(f"학습 정답 오류 {group}")
        if index.insert(row):
            added.append(row)
            counts[topic] += 1
            if counts == QUOTAS:
                return added, dev
    raise ValueError(f"유형별 생성량 부족 {counts}")


def assemble(source):
    original = check(source)
    if {s: len(rows) for s, rows in original.items()} != {
        "train": 3107,
        "validation": 155,
        "test": 164,
    }:
        raise ValueError("기준 V1 분할 크기를 확인하세요.")
    extra, dev = new_plans(original)
    route = [r for r in original["validation"] if r["task"] == "route"]
    if len(route) != 125:
        raise ValueError("V1 Route 검증 건수 오류")
    validation = route + dev
    random.Random(SEED + "/validation").shuffle(validation)
    return {
        "train": original["train"] + extra,
        "validation": validation,
        "test": original["test"],
    }


def manifest(source, records, folder):
    info = json.loads((source / "manifest.json").read_text("utf8"))
    # 'version' identifies the wire format checked by run.check, not the dataset release.
    info.update(
        dataset="intent-v2",
        parent_manifest_sha256=digest(source / "manifest.json"),
        plan_additions=QUOTAS,
        plan_validation="100 separately authored fictional cases (dev2). V1 Plan 30 excluded.",
        seed=SEED,
        max_dice_exclusive=SIMILARITY,
        files={f"{s}.jsonl": digest(folder / f"{s}.jsonl") for s in SPLITS},
        counts={
            s: dict(
                sorted(
                    Counter(
                        r["source"] + "/" + r["target"]["intent"] for r in rows
                    ).items()
                )
            )
            for s, rows in records.items()
        },
    )
    return info


def verify(source, folder, expected):
    actual = check(folder)
    if actual != expected or (folder / "manifest.json").read_bytes() != manifest_bytes(
        source, expected, folder
    ):
        raise ValueError("V2 데이터 또는 출처 정보가 생성 규칙과 다릅니다.")
    if digest(folder / "test.jsonl") != digest(source / "test.jsonl"):
        raise ValueError("최종 시험 파일이 V1과 다릅니다.")
    for split, rows in actual.items():
        print(split, dict(Counter(r["task"] for r in rows)))


def manifest_bytes(source, records, folder):
    return (
        json.dumps(manifest(source, records, folder), ensure_ascii=False, indent=2)
        + "\n"
    ).encode()


def build(source=DATA, folder=OUTPUT, *, check_only=False):
    if not check_only and folder.exists():
        raise FileExistsError(f"기존 데이터 보존을 위해 중단합니다. {folder}")
    expected = assemble(source)
    if not check_only:
        folder.mkdir(exist_ok=False)
        for s, rows in expected.items():
            with (folder / f"{s}.jsonl").open("xb") as f:
                if s == "test":
                    f.write((source / "test.jsonl").read_bytes())
                else:
                    for r in rows:
                        f.write((dumps(r) + "\n").encode())
        with (folder / "manifest.json").open("xb") as f:
            f.write(manifest_bytes(source, expected, folder))
    verify(source, folder, expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="기존 파일을 수정하지 않고 검사합니다."
    )
    build(check_only=parser.parse_args().check)
