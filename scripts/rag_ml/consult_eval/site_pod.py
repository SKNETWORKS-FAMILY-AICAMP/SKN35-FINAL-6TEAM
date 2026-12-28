"""전용 임시 Pod 내부에서 기존 이미지의 작업자를 사용한다. 외부 포트와 영구 볼륨을 만들지 않는다."""

import base64
import gzip
import json
import time
from contextlib import contextmanager

import httpx
import pilot_pod as ctl
from app.consultation.llm import ModelError
from full_inputs import encode
from full_pod import stamp
from site_exam import EXPANDED, FOUR, FRESH, ROOT, TOTAL

NAME = "buildwise-four-1200" if FOUR else f"buildwise-site-eval{TOTAL}"
if FRESH:
    NAME = "buildwise-fresh-1200"
IDLE = """import os,time,json
from pathlib import Path
import worker
root=Path('/tmp/site')
for target in ('pc','interior'):
 worker.ready(target,timeout=240)
(root/'ready').touch()
while True:
 files=sorted(root.glob('*.in'))
 if not files:
  time.sleep(.05)
  continue
 for p in files:
  result=worker.handler(json.loads(p.read_bytes()))
  tmp=p.with_suffix('.tmp')
  tmp.write_text(json.dumps(result,ensure_ascii=False))
  tmp.replace(p.with_suffix('.out'))
  p.unlink()
"""
BOOT = """import os,sys,subprocess
from pathlib import Path
path=Path('/tmp/site')
path.mkdir(exist_ok=True)
pid=path/'pid'
if not pid.exists():
 with (path/'log').open('ab') as log:
  p=subprocess.Popen([sys.executable,'-Bu','-c',sys.argv[1]],cwd='/app',start_new_session=True,stdin=subprocess.DEVNULL,stdout=log,stderr=log,env={k:v for k,v in os.environ.items() if not k.startswith('RUNPOD_')})
  pid.write_text(str(p.pid))
print('ready' if (path/'ready').exists() else 'loading')
"""
RPC = """import json,sys,base64,gzip,time
from pathlib import Path
p=Path('/tmp/site')/sys.argv[1]
out=p.with_suffix('.out')
if not out.exists() and not p.with_suffix('.in').exists():
 data=gzip.decompress(base64.b64decode(''.join(sys.argv[2:])))
 p.write_bytes(data)
 p.replace(p.with_suffix('.in'))
for _ in range(150):
 if out.exists():
  print(base64.b64encode(gzip.compress(out.read_bytes())).decode())
  break
 time.sleep(.1)
else:print('pending')
"""


class Private:
    @property
    def spent(self):
        return (time.time() - self.meta["time"]) * 4.46 / 3600

    def __init__(self, meta):
        self.meta = meta
        self.path = ROOT / "gpu_calls.jsonl"

    def infer(self, target, payload, *, limit):
        from site_run import clean

        ref = self.trace["id"] + "-" + str(len(self.trace["calls"]))
        request = clean({"input": {"target": target, "payload": payload}})
        if target == "pc":
            label = payload.get("task", "plan")
            if label == "structured":
                label = (
                    "consultation_reply" if payload.get("reply_run") else "Preference"
                )
        else:
            label = payload["response_format"]["json_schema"]["name"]
        self.trace["calls"].append(label)
        data = base64.b64encode(gzip.compress(encode(request))).decode()
        parts = [data[i : i + 3500] for i in range(0, len(data), 3500)]
        start = time.time()
        while time.time() < min(start + 175, self.meta["deadline"] - 15):
            try:
                raw = ctl.remote(RPC, ref, *parts)
            except (RuntimeError, httpx.HTTPError):
                time.sleep(3)
                continue
            if raw == "pending":
                continue
            result = json.loads(gzip.decompress(base64.b64decode(raw, validate=True)))
            with self.path.open("ab") as fp:
                fp.write(
                    encode(
                        {
                            "ref": ref,
                            "stage": label,
                            "seconds": time.time() - start,
                            "result": result,
                        }
                    )
                )
            if result.get("target") != target or not result.get("body"):
                raise ModelError("배포 이미지 작업자 오류")
            blob = result["body"].encode()
            if len(blob) > limit:
                raise ModelError("모델 응답 길이 초과")
            return blob
        raise RuntimeError("Pod 시간 경계")


def wait_ready(meta):
    last = None
    while time.time() < meta["time"] + 1100:
        status = ctl.verify_pod()["status"]
        if status in ("EXITED", "STOPPED", "ERROR"):
            raise RuntimeError("Pod 기동 확인")
        if status == "RUNNING":
            try:
                status = ctl.remote(BOOT, IDLE)
            except (RuntimeError, httpx.HTTPError):
                status = "preparing"
        if status != last:
            print("작업자", status, round(time.time() - meta["time"]), flush=True)
            last = status
        if status == "ready":
            return
        time.sleep(10)
    raise RuntimeError("작업자 준비 실패")


@contextmanager
def online(cfg):
    ctl.NAME, ctl.RUN, ctl.META = NAME, ROOT, ROOT / "pod.json"
    with httpx.Client(
        base_url="https://api.runpod.io/v2/",
        headers={"Authorization": "Bearer " + cfg["RUNPOD_API_KEY"]},
        timeout=35,
        trust_env=False,
    ) as ctl.client:
        if ctl.META.exists():
            raise ValueError("동일 자원 중복 기동 방지")
        if ctl.api("billing/balance")["balanceAmount"] < (12 if EXPANDED else 6):
            raise ValueError("잔액 확인")
        try:
            ctl.create()
            meta = ctl.metadata()
            p = ctl.verify_pod()
            if (
                p["cloud"] != "SECURE"
                or any((p.get("mounts") or {}).values())
                or float(p["cost"]) > 4.4
            ):
                raise ValueError("예상 구성과 다름")
            meta["deadline"] = meta["time"] + (
                6900 if FOUR else 9300 if EXPANDED else 4800
            )
            ctl.client.patch(
                "pods/" + meta["id"], json={"stopAt": stamp(meta["deadline"])}
            ).raise_for_status()
            ctl.META.write_bytes(encode(meta))
            wait_ready(meta)
            yield Private(meta)
        finally:
            if ctl.META.exists():
                ctl.stop()
