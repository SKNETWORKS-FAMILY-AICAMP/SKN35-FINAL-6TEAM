"""검증한 GPU 블록을 이어받고 마지막 블록을 확인한 뒤 시험용 Pod만 정지한다."""

import base64
import fcntl
import gzip
import hashlib
import json
import time

import httpx
import pilot_pod as ctl
from full_inputs import FULL, N, encode, verified
from pilot_sol import STAGES

RECEIPT = FULL / "gpu_blocks.jsonl"
HERE = "/eval"
SIZE = 96


def expected():
    with gzip.open(verified("requests.jsonl.gz"), "rb") as f:
        values = [json.loads(row) for row in f]
    blocks = []
    for domain in ["pc", "interior"]:
        rows = [(r["id"], r["input_hash"]) for r in values if r["domain"] == domain]
        blocks.extend(rows[i : i + SIZE] for i in range(0, len(rows), SIZE))
    if len(blocks) != 498 or len({k for group in blocks for k, _ in group}) != N:
        raise ValueError("GPU 입력 건수")
    return blocks


def check(rows, target):
    if [(r["id"], r["input_hash"]) for r in rows] != target:
        raise ValueError("GPU ID 또는 입력 불일치")
    if not all(
        isinstance(r[s], str) and r[s + "_seconds"] > 0 for r in rows for s in STAGES
    ):
        raise ValueError("추론 결과 형식 오류")


def blocks_received(file, plan):
    file.seek(0)
    n = 0
    while line := file.readline():
        if not line.endswith(b"\n"):
            file.truncate(file.tell() - len(line))
            break
        check(json.loads(line), plan[n])
        n += 1
    return n


def remote(code, *args):
    return ctl.remote("import os;os.chdir('/eval');" + code, *args)


def collect(file, plan, first, end):
    while first < end:
        stop = min(first + 8, end)
        raw = remote(
            """import json,sys,base64
from pathlib import Path
ledger=Path('hashes').read_text().splitlines()
for i in range(int(sys.argv[1]),int(sys.argv[2])):
 name,sha,n=ledger[i].split()
 assert name==f'{i:04d}.gz'
 print(sha,base64.b64encode(Path(name).read_bytes()).decode())
""",
            str(first),
            str(stop),
        )
        output = []
        for j, line in enumerate(raw.splitlines()):
            sha, encoded = line.split()
            blob = base64.b64decode(encoded, validate=True)
            if hashlib.sha256(blob).hexdigest() != sha:
                raise ValueError("GPU 전송 해시")
            rows = [json.loads(x) for x in gzip.decompress(blob).splitlines()]
            check(rows, plan[first + j])
            output.append(encode(rows))
        if len(output) != stop - first:
            raise ValueError("응답 블록 누락")
        file.writelines(output)
        file.flush()
        first = stop
    return first


def watch():
    plan = expected()
    with RECEIPT.open("a+b") as fp:
        fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
        start = blocks_received(fp, plan)
        while True:
            try:
                p = ctl.current()
                if p["status"] in ("STOPPED", "EXITED"):
                    if start != len(plan):
                        raise ValueError("미수신 결과는 /eval 볼륨에서 회수 필요")
                    ctl.stop()
                    break
                raw = remote("""import json
from pathlib import Path
print(json.dumps({'exit':Path('exit').read_text() if Path('exit').exists() else '', 'job':json.loads(Path('state').read_bytes()) if Path('state').exists() else {}}))""")
                now = json.loads(raw)
                state = now["job"]
                start = collect(fp, plan, start, state.get("blocks", 0))
                print("회수", start, state, flush=True)
                (FULL / "progress.json").write_text(raw)
                if now["exit"] or start == len(plan):
                    if now["exit"] not in ("", "0") or start != len(plan):
                        print(
                            remote(
                                "from pathlib import Path; print(Path('events').read_text()[-300:])"
                            )
                        )
                        ctl.stop()
                        raise ValueError("실패 상태 확인")
                    if blocks_received(fp, plan) != len(plan):
                        raise ValueError("로컬 재검증")
                    ctl.stop()
                    break
            except (RuntimeError, httpx.HTTPError) as e:
                # collect 안에서 먼저 검증해 저장한 묶음까지 현재 위치에 반영한다.
                start = blocks_received(fp, plan)
                print("통신 재시도", type(e).__name__, start, flush=True)
                time.sleep(10)
                continue
            time.sleep(65 if start < 485 else 15)
    print("전체 GPU 검증 완료", N, flush=True)
