"""기존 비공개 이미지로 240문항만 평가한다. 운영 엔드포인트나 기존 Pod는 변경하지 않는다."""

import argparse
import base64
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import time
from collections import Counter
from pathlib import Path

import httpx
from dotenv import dotenv_values
from pilot_sol import OUT, ROOT, RUN, STAGES, pilot

GPU = "NVIDIA H100 80GB HBM3"
IMAGE = "docker.io/kmin5348/buildwise-inference@sha256:2bd7f29c73d68e949c828a238b2f097861c8f984ff9e7c9506662e350e2b5362"
META = RUN / "pod.json"
DIR = "/tmp/bw240"
NAME = "buildwise-consult-pilot240"
client = None


def api(path, body=None):
    res = client.request("GET" if body is None else "POST", path, json=body)
    if not res.is_success:
        print("RunPod", path.split("/")[0], res.status_code, flush=True)
        if res.status_code in (400, 422):
            try:
                print(
                    re.sub(
                        r"[A-Za-z0-9_-]{12,}", "...", str(res.json().get("message", ""))
                    )[:240]
                )
            except ValueError:
                pass
        raise RuntimeError("RunPod HTTP 오류")
    return res.json() if res.content else {}


def inputs():
    from compare import input_id, select_cases

    single = []
    counts = Counter()
    for (q, g), r in zip(select_cases("pilot"), pilot(), strict=True):
        if q["id"] != r["id"] or input_id(q) != r["input_hash"]:
            raise ValueError("프롬프트 불일치")
        k = q["domain"], g["category"]
        if counts[k] < 4:
            single.append(q["id"])
        counts[k] += 1
    if len(single) != 48 or set(counts.values()) != {20}:
        raise ValueError("표본 수")
    return {
        "pilot.jsonl": (OUT / "pilot.jsonl").read_bytes(),
        "singles.json": json.dumps(single).encode(),
        "gpu.py": Path(__file__).with_name("pilot_gpu.py").read_bytes(),
    }


def create():
    if META.exists() or any(p["name"] == NAME for p in api("pods")["pods"]):
        raise ValueError("이전 생성 기록 확인")
    (e,) = [e for e in api("serverless")["endpoints"] if e["image"] == IMAGE]
    rate = next(
        g["price"]["secure"] for g in api("catalog/gpus")["gpus"] if g["id"] == GPU
    )
    before = api("billing/balance")["balanceAmount"]
    if not e["registry"] or not 0 < rate <= 4.39 or before < 2:
        raise ValueError("레지스트리·요금·잔액 확인")
    now = int(time.time())
    deadline = now + 24 * 60
    body = {
        "name": NAME,
        "image": IMAGE,
        "registry": e["registry"],
        "cloud": "SECURE",
        "disk": 55,
        "gpu": {"id": GPU, "count": 1, "minCudaVersion": "12.8"},
        "ports": [],
        "mounts": {},
        "startSsh": False,
        "startJupyter": False,
        "entrypoint": ["/bin/sleep"],
        "cmd": ["infinity"],
        "stopAt": dt.datetime.fromtimestamp(deadline, dt.UTC)
        .isoformat()
        .replace("+00:00", "Z"),
    }
    pod = api("pods", body)
    meta = {
        "id": pod["id"],
        "name": NAME,
        "balance": before,
        "time": now,
        "deadline": deadline,
        "rate": rate,
    }
    with META.open("x") as f:
        json.dump(meta, f)
    print("Pod 생성", pod["status"], pod.get("cost"), pod.get("stopAt"), flush=True)


def metadata():
    m = json.loads(META.read_bytes())
    if m["name"] != NAME or not re.fullmatch(r"[a-zA-Z0-9_-]+", m["id"]):
        raise ValueError("대상 확인")
    return m


def current():
    m = metadata()
    p = api("pods/" + m["id"])
    if p["name"] != m["name"] or p["id"] != m["id"] or p["image"] != IMAGE:
        raise ValueError("대상 불일치")
    return p


def stop():
    for _ in range(40):
        try:
            p = current()
            if p["status"] in ("EXITED", "STOPPED"):
                m = metadata()
                bill = {
                    "state": p["status"],
                    "mounts": bool(any((p.get("mounts") or {}).values())),
                    "rate": p["cost"],
                    "started": p.get("startedAt"),
                    "created": p.get("createdAt"),
                    "end": time.time(),
                    "elapsed": time.time() - m["time"],
                    "balance_delta": m["balance"]
                    - api("billing/balance")["balanceAmount"],
                }
                (RUN / "stopped.json").write_text(json.dumps(bill))
                print("정지 확인", bill, flush=True)
                return
            if p["status"] != "STOPPING":
                api("pods/" + p["id"] + "/action", {"action": "stop"})
        except (httpx.HTTPError, RuntimeError):
            pass
        time.sleep(4)
    raise RuntimeError("정지 확인 필요")


def remote(code, *args):
    res = api(
        "pods/" + metadata()["id"] + "/exec",
        {"command": ["python", "-c", code, *args], "timeoutSeconds": 22},
    )
    if res["exitCode"] != 0 or res["timedOut"] or res["truncated"]:
        print("Pod 실행", res["exitCode"], str(res.get("stderr", ""))[-400:])
        raise RuntimeError("원격 작업 실패")
    return res["stdout"].strip()


def verify_pod():
    p = current()
    if (
        not p.get("stopAt")
        or abs(
            dt.datetime.fromisoformat(p["stopAt"]).timestamp() - metadata()["deadline"]
        )
        > 2
        or p["cloud"] != "SECURE"
        or p["gpu"]["count"] != 1
        or p["gpu"]["id"] != GPU
        or not 0 < float(p["cost"]) <= 4.50
    ):
        raise ValueError("예약 정지 또는 요금 확인 필요")
    return p


def launch(files):
    while time.time() < metadata()["deadline"] - 780:
        p = verify_pod()
        print("Pod", p["status"], int(time.time() - metadata()["time"]), flush=True)
        if p["status"] == "RUNNING":
            try:
                ok = remote(
                    "import os;print(int(os.path.isfile('/app/qwen.gguf') and os.path.isdir('/app/base')))"
                )
                if ok != "1":
                    raise ValueError("이미지 경로 오류")
                break
            except (httpx.HTTPError, RuntimeError):
                pass
        time.sleep(9)
    else:
        raise TimeoutError("이미지 준비 제한")
    for name, raw in files.items():
        data = base64.b64encode(gzip.compress(raw)).decode()
        chunks = [data[j : j + 3400] for j in range(0, len(data), 3400)]
        remote(
            """import sys,base64,gzip,hashlib,pathlib
d=pathlib.Path('/tmp/bw240')
d.mkdir(exist_ok=True,mode=0o700)
blob=gzip.decompress(base64.b64decode(''.join(sys.argv[3:])))
assert hashlib.sha256(blob).hexdigest()==sys.argv[2]
with (d/sys.argv[1]).open('xb') as f:f.write(blob)
""",
            name,
            hashlib.sha256(raw).hexdigest(),
            *chunks,
        )
    print("입력 확인", flush=True)
    remote("""import subprocess,sys,os
os.chdir('/tmp/bw240')
env={k:v for k,v in os.environ.items() if not k.startswith('RUNPOD_')}
with open('events','xb') as f:
 p=subprocess.Popen([sys.executable,'-Bu','gpu.py'],stdin=subprocess.DEVNULL,stdout=f,stderr=f,start_new_session=True,env=env)
 open('pid','w').write(str(p.pid))
""")


def receive():
    while time.time() < metadata()["deadline"] - 65:
        state = remote("""from pathlib import Path
import os
os.chdir('/tmp/bw240')
p=Path('done')
if p.exists():print('sha',p.read_text())
else:
 log=Path('events').read_text(errors='replace')
 print('error' if 'Traceback (most recent call last)' in log else 'progress',log.strip()[-220:])
""")
        print(state, flush=True)
        if state.startswith("sha "):
            break
        if state.startswith("error"):
            raise RuntimeError("추론 오류")
        time.sleep(10)
    else:
        raise TimeoutError("예약 정지 임박")
    data = base64.b64decode(
        remote(
            "import base64;print(base64.b64encode(open('/tmp/bw240/gpu.jsonl','rb').read()).decode())"
        ),
        validate=True,
    )
    if hashlib.sha256(data).hexdigest() != state.split()[1]:
        raise ValueError("전송 불일치")
    actual = [json.loads(s) for s in data.splitlines()]
    verify_receipt(actual, pilot())
    with (RUN / "gpu_calls.jsonl").open("xb") as f:
        f.write(data)
    by_key = {(r["id"], r["stage"]): r for r in actual}
    with (RUN / "buildwise.jsonl").open("x", encoding="utf8") as fp:
        for q in pilot():
            row = {"id": q["id"], "input_hash": q["input_hash"]}
            for stage in STAGES:
                row[stage] = by_key[q["id"], stage]["text"]
            print(json.dumps(row, ensure_ascii=False), file=fp)
    print("응답 480개 회수 및 검증 완료", flush=True)


def verify_receipt(results, questions):
    expected = {
        (r["id"], r["domain"], r["input_hash"], s) for r in questions for s in STAGES
    }
    if (
        len(results) != len(expected)
        or {(r["id"], r["domain"], r["input_hash"], r["stage"]) for r in results}
        != expected
    ):
        raise ValueError("행 불일치")
    if not all(
        isinstance(r["text"], str) and r["seconds"] > 0 and r["share_seconds"] > 0
        for r in results
    ):
        raise ValueError("응답 검증")


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=["test", "run", "state", "stop"])
    action = cli.parse_args().action
    if action == "test":
        print({k: len(v) for k, v in inputs().items()})
    else:
        key = dotenv_values(ROOT / ".env", interpolate=False, encoding="utf-8-sig")[
            "RUNPOD_API_KEY"
        ]
        with httpx.Client(
            base_url="https://api.runpod.io/v2/",
            headers={"Authorization": "Bearer " + key},
            timeout=40,
            trust_env=False,
        ) as client:
            if action == "run":
                files = inputs()
                create()
                try:
                    launch(files)
                    receive()
                finally:
                    stop()
            elif action == "stop":
                stop()
            else:
                p = current()
                print(
                    p["status"],
                    p.get("stopAt"),
                    p.get("cost"),
                    bool(any((p.get("mounts") or {}).values())),
                )
