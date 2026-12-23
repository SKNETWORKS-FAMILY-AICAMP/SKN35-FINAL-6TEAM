"""맥북에서만 실행한다. 원본은 읽기 전용으로 두고 별도 디렉터리에 기록한다."""

import tempfile
from collections import Counter
from pathlib import Path

from assessment import DATA, OLD, audit, nine, pc, previous, ten, v7, v8
from scenarios import SEED, WEIGHTS, generate

# isort: split
import build_v9
import offline
import server


def replay(focus):
    rows = ten.exams()["v9"]
    predictions = v7.read(OLD / "v9-v11.json")
    raw = nine.summarize(rows, predictions)
    rendered = []
    for row, pred in zip(rows, predictions, strict=True):
        k = row["topic"]
        if k in ("balance", "cart"):
            fields = server.snapshot("v9", k, row["facts"])
            pred = {"id": row["id"], "answer": server.render(k, fields)}
        rendered.append(pred)
    after = nine.summarize(rows, rendered)
    delta = ten.changes(raw, after)
    if delta["regressed"]:
        raise ValueError("계산 결과 회귀")
    return {
        "raw": raw["passed"],
        "with_calculator": after["passed"],
        "fixed": delta["fixed"],
        "focus_fixed": sorted(set(delta["fixed"]) & set(focus["regressed"])),
    }


def validate(data):
    questions = set()
    facts = set()
    for root in (v7.HERE.parent, v7.HERE, v8.DATA, nine.DATA, ten.DATA, previous.DATA):
        for name in ("focus" if root == previous.DATA else "train", "dev", "test"):
            for x in v7.build.load(root / f"{name}.jsonl"):
                questions.add(v7.build.key(x["question"]))
                # V6에는 별도 근거가 없는 첫 질문도 있다.
                facts.add(x.get("facts", "") if root == v7.HERE.parent else x["facts"])
    stats = {}
    for split, rows in data.items():
        keys = {v7.build.key(x["question"]) for x in rows}
        info = {x["facts"] for x in rows}
        if questions & keys or facts & info:
            raise ValueError(
                (
                    "분할 중복",
                    split,
                    sorted(questions & keys)[:2],
                    sorted(facts & info)[:2],
                )
            )
        questions.update(keys)
        facts.update(info)
        stats[split] = {
            "rows": len(rows),
            "pairs": len(rows) // 2,
            "questions": len(keys),
            "topics": dict(Counter(x["topic"] for x in rows)),
            "modes": dict(Counter(x["mode"] for x in rows)),
        }
    return stats


def build(out=DATA):
    if out.exists():
        raise FileExistsError(out)
    previous.run(OLD, True)
    info = audit(ten.exams()["v9"])
    if not set(info["topics"]) <= set(WEIGHTS):
        raise ValueError("집중 개선 주제 누락")
    docs = offline.ground.offline_boards()
    retrieval = offline.run(model=False)
    if (
        docs != v7.read(nine.DATA / "sources.json")
        or retrieval["missed"]
        or retrieval["matched"] != len(docs)
        or not docs
    ):
        raise ValueError("카탈로그·제조사 근거 불일치")
    data = {name: list(generate(i)) for i, name in enumerate(("focus", "dev", "test"))}
    stats = validate(data)
    stats.update(
        seed=SEED,
        base=nine.N_TRAIN,
        v11=12500,
        v9_digest=pc.digest(nine.DATA / "train.jsonl"),
        v11_digest=pc.digest(previous.DATA / "focus.jsonl"),
    )
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        tmp = Path(folder) / "v12"
        tmp.mkdir()
        for name, rows in data.items():
            build_v9.save(tmp / f"{name}.jsonl", rows)
        v7.write(tmp / "regressions-74.json", info)
        v7.write(tmp / "retrieval.json", retrieval)
        v7.write(tmp / "calculator.json", replay(info["groups"]))
        stats["files"] = {p.name: pc.digest(p) for p in sorted(tmp.iterdir())}
        v7.write(tmp / "audit.json", stats)
        tmp.rename(out)
    print(stats["focus"], flush=True)


if __name__ == "__main__":
    build()
