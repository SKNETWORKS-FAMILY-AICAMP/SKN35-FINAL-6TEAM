"""Prepare V3 from V2 locally. No model, adapter, or prediction files are needed."""

import argparse
import hashlib
import json
import random
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from prepare_v2 import SIMILARITY, InputIndex
from run import DATA, SPLITS, check, digest, dumps, valid
from scenarios import example
from scenarios_v3 import FAMILIES

SOURCE = DATA.with_name("intent-v2")
OUTPUT = DATA.with_name("intent-v3")
SEED = "pc-intent-v3"


def new_plans(index):
    """The sampler gets only a duplicate filter. It cannot consult evaluation labels."""
    for family, (size, propose) in FAMILIES.items():
        rng = random.Random(f"{SEED}/{family}")
        accepted = 0
        for _ in range(40 * size):
            turns, fields = propose(rng)
            group = f"pc3-{family}-{accepted + 1:03}"
            row = example("synthetic", group, turns, **fields)
            if not valid(row["target"], "plan"):
                raise ValueError(f"잘못된 학습 정답 {group}")
            if index.insert(row):
                yield row
                accepted += 1
                if accepted == size:
                    break
        else:
            raise ValueError(f"{family} 중복 제거 후 생성량 부족 {accepted}/{size}")


def dataset_files(source, legacy):
    parent = json.loads((source / "manifest.json").read_text("utf8"))
    if parent.get("dataset") != "intent-v2" or parent.get("parent_manifest_sha256") != digest(
        legacy / "manifest.json"
    ):
        raise ValueError("V1과 V2의 출처 정보를 확인하세요.")
    original = check(source)
    # V2 replaced the V1 Plan validation set. Keep both generations of held-out inputs out.
    index = InputIndex()
    for split, rows in original.items():
        for row in rows:
            index.insert(row, reference=True, held_out=split != "train")
    old = json.loads((legacy / "manifest.json").read_text("utf8"))
    if digest(legacy / "validation.jsonl") != old["files"]["validation.jsonl"]:
        raise ValueError("V1 검증 파일이 변경됐습니다.")
    for line in (legacy / "validation.jsonl").read_text("utf8").splitlines():
        index.insert(json.loads(line), reference=True, held_out=True)

    added = list(new_plans(index))
    files = {f"{s}.jsonl": (source / f"{s}.jsonl").read_bytes() for s in SPLITS}
    if any(hashlib.sha256(b).hexdigest() != parent["files"][k] for k, b in files.items()):
        raise ValueError("V2 원본이 생성 중 변경됐습니다.")
    previous = files["train.jsonl"]
    if not previous.endswith(b"\n"):
        raise ValueError("V2 학습 파일의 마지막 줄을 확인하세요.")
    files["train.jsonl"] = previous + "".join(dumps(row) + "\n" for row in added).encode()
    counts = Counter(parent["counts"]["train"])
    counts.update(f"synthetic/{row['target']['intent']}" for row in added)
    parent["counts"]["train"] = dict(sorted(counts.items()))
    parent.update(
        dataset="intent-v3",
        parent_manifest_sha256=digest(source / "manifest.json"),
        plan_additions={name: size for name, (size, _) in FAMILIES.items()},
        plan_validation="Unchanged V2 development set. No validation or test labels sampled.",
        seed=SEED,
        max_dice_exclusive=SIMILARITY,
        files={name: hashlib.sha256(content).hexdigest() for name, content in files.items()},
    )
    files["manifest.json"] = (json.dumps(parent, ensure_ascii=False, indent=2) + "\n").encode()
    return files


def build(source=SOURCE, legacy=DATA, folder=OUTPUT, *, check_only=False):
    if not check_only and folder.exists():
        raise FileExistsError(f"기존 폴더를 보존합니다. {folder}")
    files = dataset_files(source, legacy)
    if check_only:
        for name, data in files.items():
            if (folder / name).read_bytes() != data:
                raise ValueError(f"V3 재생성 결과와 불일치 {name}")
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
    parser.add_argument("--check", action="store_true", help="기존 V3를 수정하지 않고 재현성 검사")
    build(check_only=parser.parse_args().check)
