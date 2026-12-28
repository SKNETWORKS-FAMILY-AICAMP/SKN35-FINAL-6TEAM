"""240건 사전 시험 제외, 동일한 고정 입력만 양쪽으로 전달한다."""

import gzip
import hashlib
import json
import os
import re
from collections import Counter

from pilot_sol import MODEL, OUT, STAGES, pilot
from pilot_sol import RUN as PILOT

FULL = OUT / "full-48000"
SHARD = 1990
N = 47760


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def prompts(q):
    for stage in STAGES:
        yield {
            "custom_id": q["id"] + "-" + stage,
            "method": "POST",
            "url": "/v1/responses",
            "body": {
                "model": MODEL,
                "input": q[stage],
                "store": False,
                "reasoning": {"effort": "low"},
                "max_output_tokens": 1024,
            },
        }


def read(path):
    with path.open("rb") as fp:
        for line in fp:
            yield json.loads(line)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verified(name):
    path = FULL / name
    if sha(path) != json.loads((FULL / "inputs.json").read_bytes())["sha"][name]:
        raise ValueError("원본과 다른 입력")
    return path


def prepare():
    from compare import input_id, load, select_cases
    from prepare_exam import messages

    old = {q["id"]: q for q in pilot()}
    for name in ("sol", "buildwise"):
        results = load(PILOT / (name + ".jsonl"))
        if {k: q["input_hash"] for k, q in results.items()} != {
            k: q["input_hash"] for k, q in old.items()
        }:
            raise ValueError("사전 평가 확인")
    FULL.mkdir(exist_ok=True)
    if (FULL / "inputs.json").exists():
        raise FileExistsError("시험 입력 보호")
    entries = []
    counts = Counter()
    paths = []
    with gzip.open(FULL / "requests.jsonl.gz", "wb", compresslevel=3) as archive:
        for q, g in select_cases("all"):
            r = {
                "id": q["id"],
                "domain": q["domain"],
                "input_hash": input_id(q),
                **{s: messages(q, s) for s in STAGES},
            }
            if q["id"] in old:
                if old.pop(q["id"]) != r:
                    raise ValueError("사전 시험 불일치")
                continue
            if not q["synthetic"] or re.search(
                r"@|https?://|01[016789]-\d{3,4}-\d{4}|sk-[A-Za-z0-9]{10,}|<\|",
                json.dumps(r, ensure_ascii=False),
                re.IGNORECASE,
            ):
                raise ValueError("입력 출처 확인 " + q["id"])
            counts[q["domain"], g["category"]] += 1
            archive.write(encode(r))
            entries.extend(encode(x) for x in prompts(r))
            if len(entries) == SHARD * 2:
                path = FULL / f"sol-input-{len(paths):02d}.jsonl"
                path.write_bytes(b"".join(entries))
                paths.append(path)
                entries.clear()
    if (
        entries
        or old
        or sum(counts.values()) != N
        or len(paths) != 24
        or max(p.stat().st_size for p in paths) >= 200_000_000
    ):
        raise ValueError("전체 단위")
    paths.append(FULL / "requests.jsonl.gz")
    info = {
        "pilot": 240,
        "new": N,
        "shards": 24,
        "per_file": SHARD * 2,
        "counts": {"/".join(k): v for k, v in counts.items()},
        "sha": {p.name: sha(p) for p in paths},
    }
    (FULL / "inputs.json").write_text(json.dumps(info, indent=2))
    print(info["counts"], paths[-1].stat().st_size, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    prepare()
