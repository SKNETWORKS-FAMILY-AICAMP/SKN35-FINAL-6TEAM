"""Build the local V4 files and replay their construction without loading a model."""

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
    check,
    digest,
    dumps,
    valid,
)
from scenarios import example
from scenarios_v4 import FAMILIES, ROUTE_PER_INTENT, route
from validation_v4 import development

SOURCE = DATA.with_name("intent-v3")
OUTPUT = DATA.with_name("intent-v4")
SEED = "pc-intent-v4"


def new_training(index):
    """Draw candidates from independent RNG streams. Only the duplicate filter sees inputs."""
    families = {
        **FAMILIES,
        **{
            f"route-{intent}": (ROUTE_PER_INTENT, partial(route, intent=intent))
            for intent in sorted(ROUTES)
        },
    }
    for family, (size, propose) in families.items():
        rng = random.Random(f"{SEED}/{family}")
        count = 0
        for _ in range(60 * size):
            turns, target = propose(rng)
            group = f"pc4-{family}-{count + 1:03}"
            if family in FAMILIES:
                row = example("synthetic", group, turns, **target)
            else:
                row = {
                    "source": "synthetic_route",
                    "task": "route",
                    "group": group,
                    "turns": turns,
                    "target": target,
                }
            if not valid(row["target"], row["task"]):
                raise ValueError(f"잘못된 학습 정답 {group}")
            if index.insert(row):
                yield row
                count += 1
                if count == size:
                    break
        else:
            raise ValueError(f"{family} 중복 제거 후 생성량 부족 {count}/{size}")


def additions(original, legacy_validation):
    index = InputIndex()
    training_turns = set()
    for split, rows in original.items():
        for row in rows:
            index.insert(row, reference=True, held_out=split != "train")
            if split == "train":
                training_turns.update(clean(t) for t in row["turns"][::2])
    for row in legacy_validation:
        index.insert(row, reference=True, held_out=True)
    dev = list(development())
    for row in dev:
        if any(clean(t) in training_turns for t in row["turns"][::2]) or not index.insert(
            row, held_out=True
        ):
            raise ValueError(f"신규 검증 중복 또는 유사도 초과 {row['group']}")
    for task, classes in (("route", ROUTES), ("plan", INTENTS)):
        if {r["target"]["intent"] for r in dev if r["task"] == task} != classes:
            raise ValueError(f"신규 검증 의도 누락 {task}")
    random.Random(SEED + "/dev").shuffle(dev)
    return list(new_training(index)), dev


def lines(rows):
    return "".join(dumps(row) + "\n" for row in rows).encode()


def dataset_files(source):
    parent = json.loads((source / "manifest.json").read_text("utf8"))
    if parent.get("dataset") != "intent-v3":
        raise ValueError("V3 데이터가 필요합니다.")
    original = check(source)
    # Both V2 and V3 use the same development set. Include V1's retired cases too.
    older = parent
    for version in ("v2", "v1"):
        folder = source.with_name(f"intent-{version}")
        if digest(folder / "manifest.json") != older["parent_manifest_sha256"]:
            raise ValueError(f"{version} 출처 불일치")
        older = json.loads((folder / "manifest.json").read_text("utf8"))
        if older["files"]["test.jsonl"] != parent["files"]["test.jsonl"]:
            raise ValueError("최종 시험 해시 불일치")
        if (
            version == "v2"
            and older["files"]["validation.jsonl"] != parent["files"]["validation.jsonl"]
        ):
            raise ValueError("V2와 V3 검증셋 불일치")
    legacy = source.with_name("intent-v1") / "validation.jsonl"
    if digest(legacy) != older["files"]["validation.jsonl"]:
        raise ValueError("V1 검증 해시 불일치")
    extra, dev = additions(original, [json.loads(s) for s in legacy.read_text("utf8").splitlines()])
    files = {f"{s}.jsonl": (source / f"{s}.jsonl").read_bytes() for s in SPLITS}
    if any(hashlib.sha256(b).hexdigest() != parent["files"][k] for k, b in files.items()):
        raise ValueError("V3 원본이 변경됐습니다.")
    if not files["train.jsonl"].endswith(b"\n"):
        raise ValueError("V3 학습 파일의 마지막 줄을 확인하세요.")
    files["train.jsonl"] += lines(extra)
    files[f"{NEW_VALIDATION}.jsonl"] = lines(dev)
    for split, rows in (("train", original["train"] + extra), (NEW_VALIDATION, dev)):
        counts = Counter(r["source"] + "/" + r["target"]["intent"] for r in rows)
        parent["counts"][split] = dict(sorted(counts.items()))
    parent.update(
        dataset="intent-v4",
        parent_manifest_sha256=digest(source / "manifest.json"),
        plan_additions={k: n for k, (n, _) in FAMILIES.items()},
        route_additions_per_intent=ROUTE_PER_INTENT,
        plan_validation="Frozen V2/V3 validation and separately authored validation_new.",
        seed=SEED,
        max_dice_exclusive=SIMILARITY,
        files={name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
    )
    files["manifest.json"] = (json.dumps(parent, ensure_ascii=False, indent=2) + "\n").encode()
    return files


def build(source=SOURCE, folder=OUTPUT, *, check_only=False):
    if not check_only and folder.exists():
        raise FileExistsError(f"기존 폴더를 보존합니다. {folder}")
    files = dataset_files(source)
    if check_only:
        for name, data in files.items():
            if (folder / name).read_bytes() != data:
                raise ValueError(f"V4 재생성 불일치 {name}")
        check(folder)
        return
    with TemporaryDirectory(dir=folder.parent) as temp:
        staged = Path(temp) / folder.name
        staged.mkdir()
        for name, data in files.items():
            with (staged / name).open("xb") as f:
                f.write(data)
        check(staged)
        staged.rename(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="파일을 변경하지 않고 재현성 검사")
    build(check_only=parser.parse_args().check)
