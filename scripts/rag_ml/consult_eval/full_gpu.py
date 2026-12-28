"""전체 시험의 원격 추론. 채점표와 계정 인증 없이 각 결과 블록을 먼저 확정한다."""

import gzip
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from pilot_gpu import APP, STAGES, pc_runner, room_runner

DIR = Path("/eval")
BLOCK = 96


def write(path, blob):
    path = DIR / path
    tmp = path.with_suffix(".part")
    tmp.write_bytes(blob)
    tmp.replace(path)


def execute(group, runner):
    results = [{k: q[k] for k in ("id", "input_hash")} for q in group]
    for stage in STAGES:
        responses = runner(group, stage)
        for row, (text, elapsed, tokens) in zip(results, responses, strict=True):
            row[stage] = text
            row[stage + "_tokens"] = tokens
            row[stage + "_seconds"] = elapsed
    return results


def main():
    os.umask(0o077)
    sys.path[:0] = [
        str(APP),
        str(APP / "scripts/rag_ml/pc_intent"),
        str(APP / "scripts/rag_ml/interior_sft"),
    ]
    with gzip.open(DIR / "requests.jsonl.gz", "rb") as f:
        rows = [json.loads(x) for x in f]
    if len(rows) != 47760 or len({q["id"] for q in rows}) != len(rows):
        raise ValueError("전체 입력 수")
    start = time.time()
    state = {"start": start, "rows": 0, "blocks": 0}
    for domain in ("pc", "interior"):
        state.update(domain=domain, phase="loading")
        write("state", json.dumps(state).encode())
        section = [q for q in rows if q["domain"] == domain]
        if len(section) != 23880:
            raise ValueError("분야별 수")
        runner = pc_runner() if domain == "pc" else room_runner(24, 420)
        state["phase"] = "running"
        write("state", json.dumps(state).encode())
        for i in range(0, len(section), BLOCK):
            batch = section[i : i + BLOCK]
            result = execute(batch, runner)
            data = gzip.compress(
                b"".join(
                    (
                        json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n"
                    ).encode()
                    for r in result
                )
            )
            name = f"{state['blocks']:04d}.gz"
            write(name, data)
            with (DIR / "hashes").open("a") as fp:
                print(name, hashlib.sha256(data).hexdigest(), len(batch), file=fp)
            state["blocks"] += 1
            state["rows"] += len(batch)
            state["elapsed"] = round(time.time() - start, 3)
            write("state", json.dumps(state).encode())
        del runner
    state["phase"] = "verified"
    if state["rows"] != len(rows):
        raise ValueError("행 개수")
    write("state", json.dumps(state).encode())


if __name__ == "__main__":
    main()
