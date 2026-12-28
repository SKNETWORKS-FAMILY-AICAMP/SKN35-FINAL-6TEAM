"""의도 평가용 정답·입력 분리 및 회수 후 채점. 실제 추론은 pod_intent에서 담당한다."""

import argparse
import hashlib
import json
import sys
from collections import Counter

import retest_cases as cases
import run

OUT = run.DATA.parent / "intent-rag-retest"
BASE = run.HERE.parents[2] / "var/buildwise-serverless/base"
VERSIONS = ("base", "v1", "v2", "v3", "v4", "v5")
BATCH = 48


def release():
    from runpod_worker import verify_files

    archive = BASE.parent / "pc-v5.zip"
    folder = run.DATA.parent / "runpod" / ("pc-v5-" + run.digest(archive))
    meta = json.loads((folder / "release.json").read_bytes())
    rev = meta["revision"]
    verify_files(folder, BASE / rev, "unsloth/Meta-Llama-3.1-8B-Instruct-bnb-4bit", rev)
    return folder, meta


def prompt(row):
    return {"id": row["id"], "task": row["task"], "messages": run.messages(row)}


def freeze(path, content, verify):
    if verify:
        if path.read_text("utf8") != content:
            raise ValueError(f"기록 변경 {path.name}")
    else:
        with path.open("x", encoding="utf8") as f:
            f.write(content)


def build(verify=False):
    sys.path.insert(0, str(run.HERE.parent / "pc_sft/v9"))
    from run_v9 import MacTokenizer

    _, meta = release()
    tok = MacTokenizer(meta["revision"])
    rows = cases.generate(cases.prior_index())
    inputs = [prompt(x) for x in rows]
    ids = [
        tok.apply_chat_template(
            x["messages"], tokenize=True, add_generation_prompt=True
        )
        for x in inputs
    ]
    max_width = max(map(len, ids))
    if (
        len({tuple(seq) for seq in ids}) != sum(cases.COUNTS.values())
        or max_width + run.MAX_NEW > run.MAX_LENGTH
    ):
        raise ValueError("토큰 중복 또는 한도 초과")
    OUT.mkdir(exist_ok=True)
    for name, data in (("questions", rows), ("inputs", inputs)):
        freeze(
            OUT / (name + ".jsonl"), "".join(run.dumps(r) + "\n" for r in data), verify
        )
    spec = {
        "train": cases.TRAIN,
        "seed": cases.SEED,
        "batch": BATCH,
        "models": VERSIONS,
        "revision": meta["revision"],
        "max_prompt": max_width,
        "counts": dict(Counter(r["task"] for r in rows)),
        "history": sum(len(r["turns"]) > 1 for r in rows),
        "input_ids_sha256": hashlib.sha256(run.dumps(ids).encode()).hexdigest(),
        "questions": run.digest(OUT / "questions.jsonl"),
        "inputs": run.digest(OUT / "inputs.jsonl"),
    }
    freeze(OUT / "intent-spec.json", json.dumps(spec, indent=2) + "\n", verify)
    print("의도 문항 PASS", spec["counts"], spec["history"], max_width)


def read_rows():
    spec = json.loads((OUT / "intent-spec.json").read_bytes())
    groups = []
    for name in ("questions", "inputs"):
        file = OUT / (name + ".jsonl")
        if run.digest(file) != spec[name]:
            raise ValueError("시험 변경")
        groups.append(
            [json.loads(line) for line in file.read_text("utf8").splitlines()]
        )
    rows, inputs = groups
    if (
        inputs != [prompt(r) for r in rows]
        or Counter(r["task"] for r in rows) != cases.COUNTS
        or len({r["id"] for r in rows}) != len(rows)
        or spec["models"] != list(VERSIONS)
    ):
        raise ValueError("시험 형식·정답 분리 오류")
    return rows


def measure(rows, answers):
    if [r["id"] for r in rows] != [a["id"] for a in answers] or any(
        not isinstance(a["answer"], str) for a in answers
    ):
        raise ValueError("답변 ID·순서·형식 오류")
    stats = {}
    for name in ("route", "plan", "history"):
        pairs = [
            (r, a["answer"])
            for r, a in zip(rows, answers, strict=True)
            if (
                len(r["turns"]) > 1 and r["task"] == "plan"
                if name == "history"
                else r["task"] == name
            )
        ]
        subset, texts = zip(*pairs, strict=True)
        stats[name] = run.score(subset, texts)
    return stats


def verify():
    rows = read_rows()
    spec = json.loads((OUT / "intent-spec.json").read_bytes())
    fingerprint = run.digest(OUT / "SHA256SUMS")
    sums = (OUT / "intent-results.sha256").read_text().splitlines()
    expected = []
    scores = {}
    for name in VERSIONS:
        path = OUT / f"intent-results/{name}.json"
        block = json.loads(path.read_bytes())
        if block["model"] != name or block["run"] != fingerprint:
            raise ValueError("다른 실행의 결과")
        expected.append(f"{run.digest(path)}  intent-results/{name}.json")
        scores[name] = measure(rows, block["answers"])
    if sorted(sums) != sorted(expected):
        raise ValueError("Pod 원본 해시 불일치")
    record = {"spec": spec, "files": expected, "scores": scores}
    out = OUT / "intent.json"
    freeze(
        out,
        json.dumps(record, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        out.exists(),
    )
    print(
        {
            k: (v["route"]["accuracy"], v["plan"]["accuracy"], v["plan"]["exact_match"])
            for k, v in scores.items()
        }
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "check", "verify"))
    action = parser.parse_args().mode
    if action == "verify":
        verify()
    else:
        build(action == "check")
