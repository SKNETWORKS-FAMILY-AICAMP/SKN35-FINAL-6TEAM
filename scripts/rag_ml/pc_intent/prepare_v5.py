"""Reproducible offline V5 preparation. Old runs and model outputs are never opened."""

import argparse
import hashlib
import json
import random
from collections import Counter
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from prepare import clean
from prepare_v2 import SIMILARITY, InputIndex
from run import (
    DATA,
    INTENTS,
    NEW_VALIDATION,
    ROUTES,
    SPLITS,
    V5_VALIDATION,
    check,
    digest,
    dumps,
    valid,
)
from scenarios import example
from scenarios_v5 import FAMILIES, ROUTE_PER_INTENT, route
from validation_v5 import development

SOURCE = DATA.with_name("intent-v4")
OUTPUT = DATA.with_name("intent-v5")
SEED = "pc-intent-v5"


def new_training(index):
    families = dict(FAMILIES)
    for intent in sorted(ROUTES):
        families[f"route-{intent}"] = (ROUTE_PER_INTENT, partial(route, intent=intent))
    for name, (size, draw) in families.items():
        rng = random.Random(f"{SEED}/{name}")
        accepted = 0
        for _ in range(60 * size):
            turns, target = draw(rng)
            group = f"pc5-{name}-{accepted + 1:03}"
            if name in FAMILIES:
                row = example("synthetic", group, turns, **target)
            else:
                row = {
                    "source": "synthetic_route",
                    "group": group,
                    "task": "route",
                    "turns": turns,
                    "target": target,
                }
            if not valid(row["target"], row["task"]):
                raise ValueError(f"잘못된 V5 학습 정답 {group}")
            if index.insert(row):
                yield row
                accepted += 1
                if accepted == size:
                    break
        else:
            raise ValueError(f"{name} 유사도 검사 후 수량 부족 {accepted}/{size}")


def additions(original, legacy):
    # Only customer utterances and their fingerprints enter the exclusion index.
    index = InputIndex()
    train_turns = set()
    for split, rows in original.items():
        for row in rows:
            index.insert(row, reference=True, held_out=split != "train")
            if split == "train":
                train_turns.update(clean(t) for t in row["turns"][::2])
    for row in legacy:
        index.insert(row, reference=True, held_out=True)
    dev = list(development())
    for row in dev:
        if any(clean(t) in train_turns for t in row["turns"][::2]) or not index.insert(
            row, held_out=True
        ):
            raise ValueError(f"신규 검증 중복 또는 유사도 초과 {row['group']}")
    for task, labels in (("plan", INTENTS), ("route", ROUTES)):
        if {x["target"]["intent"] for x in dev if x["task"] == task} != labels:
            raise ValueError(f"{task} 검증 의도 누락")
    random.Random(SEED + "/dev").shuffle(dev)
    return list(new_training(index)), dev


def ancestry(source, parent):
    # V1 has Plan questions retired before V2. All other older splits are also in V4.
    for version in ("v3", "v2", "v1"):
        folder = source.with_name(f"intent-{version}")
        file = folder / "manifest.json"
        if digest(file) != parent["parent_manifest_sha256"]:
            raise ValueError(f"{version} 출처 해시 불일치")
        older = json.loads(file.read_text("utf8"))
        for split in ("test",) if version == "v1" else ("validation", "test"):
            name = f"{split}.jsonl"
            if older["files"][name] != parent["files"][name]:
                raise ValueError(f"{version} {split} 해시 불일치")
        parent = older
    legacy = source.with_name("intent-v1") / "validation.jsonl"
    if digest(legacy) != parent["files"][legacy.name]:
        raise ValueError("V1 검증 파일이 변경됐습니다.")
    return [json.loads(line) for line in legacy.read_text("utf8").splitlines()]


def dataset_files(source):
    manifest = source / "manifest.json"
    fingerprint = digest(manifest)
    info = json.loads(manifest.read_text("utf8"))
    if info.get("dataset") != "intent-v4":
        raise ValueError("기준 V4 데이터가 필요합니다.")
    original = check(source)
    extra, dev = additions(original, ancestry(source, info))
    files = {f"{s}.jsonl": (source / f"{s}.jsonl").read_bytes() for s in (*SPLITS, NEW_VALIDATION)}
    if digest(manifest) != fingerprint or any(
        hashlib.sha256(content).hexdigest() != info["files"][name]
        for name, content in files.items()
    ):
        raise ValueError("생성 중 V4 원본이 변경됐습니다.")
    if not files["train.jsonl"].endswith(b"\n"):
        raise ValueError("V4 학습 파일의 마지막 줄을 확인하세요.")
    for split, records in (("train", extra), (V5_VALIDATION, dev)):
        name = f"{split}.jsonl"
        files[name] = files.get(name, b"") + "".join(dumps(r) + "\n" for r in records).encode()
        counts = Counter(info["counts"].get(split, {}))
        counts.update(r["source"] + "/" + r["target"]["intent"] for r in records)
        info["counts"][split] = dict(sorted(counts.items()))
    info.update(
        dataset="intent-v5",
        parent_manifest_sha256=fingerprint,
        seed=SEED,
        plan_additions={k: n for k, (n, _) in FAMILIES.items()},
        route_additions_per_intent=ROUTE_PER_INTENT,
        plan_validation="Unchanged validation and validation_new plus separately authored validation_v5.",
        max_dice_exclusive=SIMILARITY,
        files={k: hashlib.sha256(v).hexdigest() for k, v in files.items()},
    )
    files["manifest.json"] = (json.dumps(info, ensure_ascii=False, indent=2) + "\n").encode()
    return files


def build(source=SOURCE, folder=OUTPUT, *, check_only=False):
    if not check_only and folder.exists():
        raise FileExistsError(f"기존 폴더를 보존합니다. {folder}")
    files = dataset_files(source)
    if check_only:
        for name, content in files.items():
            if (folder / name).read_bytes() != content:
                raise ValueError(f"V5 재생성 불일치 {name}")
        check(folder)
        return
    with TemporaryDirectory(dir=folder.parent) as temp:
        staged = Path(temp) / folder.name
        staged.mkdir()
        for name, content in files.items():
            with (staged / name).open("xb") as f:
                f.write(content)
        check(staged)
        staged.rename(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="기존 파일을 수정하지 않고 재현성 검사"
    )
    build(check_only=parser.parse_args().check)
