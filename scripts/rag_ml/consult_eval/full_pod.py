"""전체 평가 Pod 제어. 원격 실행에 필요한 합성 입력과 추론기만 전송한다."""

import argparse
import base64
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import time
from pathlib import Path

import httpx
import pilot_pod as ctl
from dotenv import dotenv_values
from full_inputs import FULL, verified
from pilot_sol import ROOT

BASE = "https://api.runpod.io/v2/"
NAME = "buildwise-consult-full48"
META = FULL / "pod.json"
# 작업 중 맥북과 연결이 끊기더라도 Pod 자체 인증으로 종료한다.
BOOT = """import os,time,json,subprocess,sys
from pathlib import Path
from http.client import HTTPSConnection
os.chdir('/eval')
os.umask(0o077)
Path('boot').write_text(str(bool(os.getenv('RUNPOD_API_KEY') and os.getenv('RUNPOD_POD_ID'))))
while not Path('launch').exists():time.sleep(2)
try:
 env={k:v for k,v in os.environ.items() if not k.startswith('RUNPOD_')}
 with open('events','ab') as f:
  status=subprocess.call([sys.executable,'-Bu','full_gpu.py'],env=env,stdout=f,stderr=f)
except Exception:
 status=255
Path('exit').write_text(str(status))
os.sync()
for _ in range(75):
 if Path('collected').exists():break
 time.sleep(2)
for _ in range(5):
 try:
  c=HTTPSConnection('api.runpod.io',timeout=12)
  c.request('POST','/v2/pods/'+os.environ['RUNPOD_POD_ID']+'/action',body=b'{"action":"stop"}',headers={'Authorization':'Bearer '+os.environ['RUNPOD_API_KEY'],'Content-Type':'application/json'})
  if c.getresponse().status in (200,202,204):break
 except Exception:pass
 time.sleep(8)
while True:time.sleep(60)
"""


def stamp(t):
    return dt.datetime.fromtimestamp(t, dt.UTC).isoformat().replace("+00:00", "Z")


def create():
    if META.exists() or any(p["name"] == NAME for p in ctl.api("pods")["pods"]):
        raise ValueError("중복 생성 방지")
    (ep,) = [e for e in ctl.api("serverless")["endpoints"] if e["image"] == ctl.IMAGE]
    rate = next(
        g["price"]["secure"]
        for g in ctl.api("catalog/gpus")["gpus"]
        if g["id"] == ctl.GPU
    )
    balance = ctl.api("billing/balance")["balanceAmount"]
    if not ep["registry"] or not 0 < rate <= 4.39 or balance < 23:
        raise ValueError("요금 또는 이미지 확인")
    start = int(time.time())
    body = {
        "name": NAME,
        "image": ctl.IMAGE,
        "registry": ep["registry"],
        "cloud": "SECURE",
        "disk": 55,
        "gpu": {"id": ctl.GPU, "count": 1, "minCudaVersion": "12.8"},
        "ports": [],
        "mounts": {"persistent": {"size": 10, "path": "/eval"}},
        "startSsh": False,
        "startJupyter": False,
        "entrypoint": ["python", "-u", "-c"],
        "cmd": ["exec(" + repr(BOOT) + ")"],
        "stopAt": stamp(start + 1800),
    }
    res = ctl.client.post("pods", json=body)
    if not res.is_success:
        try:
            err = res.json()
            print(
                res.status_code,
                str(err.get("detail", ""))[:260],
                str(err.get("errors"))[:300],
            )
        finally:
            raise RuntimeError("Pod 생성 오류")
    p = res.json()
    with META.open("x") as f:
        json.dump(
            {
                "name": NAME,
                "id": p["id"],
                "time": start,
                "balance": balance,
                "rate": rate,
                "deadline": start + 18600,
            },
            f,
        )
    try:
        data = ctl.current()
        if (
            not data.get("stopAt")
            or abs(dt.datetime.fromisoformat(data["stopAt"]).timestamp() - start - 1800)
            > 2
            or data["cloud"] != "SECURE"
            or data["gpu"]["id"] != ctl.GPU
            or data["gpu"]["count"] != 1
            or float(data["cost"]) > 4.46
            or data["mounts"]["persistent"]["path"] != "/eval"
            or data["mounts"]["persistent"]["size"] != 10
        ):
            raise ValueError("생성 조건 확인 필요")
        print("생성", data["status"], data["stopAt"], data["cost"], flush=True)
    except Exception:
        ctl.stop()
        raise


def remote(code, *args):
    return ctl.remote("import os;os.chdir('/eval');" + code, *args)


def wait():
    while time.time() < ctl.metadata()["time"] + 1550:
        p = ctl.current()
        if p["status"] == "RUNNING":
            try:
                if remote("print(open('boot').read())") in ("True", "False"):
                    print(
                        "컨테이너 기동",
                        int(time.time() - ctl.metadata()["time"]),
                        flush=True,
                    )
                    return
            except (RuntimeError, httpx.HTTPError):
                pass
        if p["status"] in ("EXITED", "STOPPED"):
            break
        time.sleep(12)
    raise TimeoutError("기동 시간 초과")


def sendfile(name, data):
    unit = 155000

    def put(i):
        block = data[i : i + unit]
        b = base64.b64encode(block).decode()
        for retry in range(5):
            try:
                remote(
                    """import sys,hashlib,base64
from pathlib import Path
s=base64.b64decode(''.join(sys.argv[3:]))
assert hashlib.sha256(s).hexdigest()==sys.argv[2] and not Path('launch').exists()
Path(sys.argv[1]).write_bytes(s)""",
                    name + f".part{i:09d}",
                    hashlib.sha256(block).hexdigest(),
                    *[b[j : j + 3500] for j in range(0, len(b), 3500)],
                )
                return
            except (RuntimeError, httpx.HTTPError):
                if retry == 4:
                    raise
                time.sleep(2**retry)

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(put, range(0, len(data), unit)))
    remote(
        """from pathlib import Path
import sys,hashlib
p=Path(sys.argv[1])
parts=sorted(Path('.').glob(p.name+'.part*'))
s=b''.join(x.read_bytes() for x in parts)
assert hashlib.sha256(s).hexdigest()==sys.argv[2] and not Path('launch').exists()
p.write_bytes(s)
for x in parts:x.unlink()""",
        name,
        hashlib.sha256(data).hexdigest(),
    )
    print("확인", name, len(data), flush=True)


def start():
    wait()
    meta = ctl.metadata()
    if remote("print(int(os.path.isfile('launch')))") != "0":
        raise ValueError("이미 실행 중")
    for s in ["pilot_gpu.py", "full_gpu.py"]:
        sendfile(s, Path(__file__).with_name(s).read_bytes())
    sendfile("requests.jsonl.gz", verified("requests.jsonl.gz").read_bytes())
    remote("""import gzip,json
with gzip.open('requests.jsonl.gz','rb') as f:
 ids={json.loads(x)['id'] for x in f}
assert len(ids)==47760 and os.path.isfile('/app/qwen.gguf') and os.path.isdir('/app/base')
""")
    r = ctl.client.patch("pods/" + meta["id"], json={"stopAt": stamp(meta["deadline"])})
    r.raise_for_status()
    ctl.verify_pod()
    print(
        "원격 시작",
        remote(
            "from pathlib import Path;Path('launch').touch(exist_ok=False); print(open('boot').read())"
        ),
        stamp(meta["deadline"]),
        flush=True,
    )


def progress():
    p = ctl.current()
    print(
        p["status"],
        p["stopAt"],
        round(time.time() - ctl.metadata()["time"]),
        flush=True,
    )
    if p["status"] == "RUNNING":
        print(
            remote("""from pathlib import Path
for n in ('boot','state','exit'):
 if Path(n).exists():print(n,Path(n).read_text()[:340])
if Path('events').exists():print(Path('events').read_text(errors='replace')[-280:])"""),
            flush=True,
        )


def main():
    args = argparse.ArgumentParser()
    args.add_argument(
        "action", choices=["create", "start", "progress", "stop", "watch"]
    )
    opt = args.parse_args()
    os.umask(0o077)
    ctl.NAME, ctl.RUN, ctl.META = NAME, FULL, META
    key = dotenv_values(ROOT / ".env", interpolate=False, encoding="utf-8-sig")[
        "RUNPOD_API_KEY"
    ]
    with httpx.Client(
        base_url=BASE,
        headers={"Authorization": "Bearer " + key},
        timeout=45,
        trust_env=False,
    ) as ctl.client:
        if opt.action == "watch":
            from full_results import watch

            watch()
        else:
            {"create": create, "start": start, "progress": progress, "stop": ctl.stop}[
                opt.action
            ]()


if __name__ == "__main__":
    main()
