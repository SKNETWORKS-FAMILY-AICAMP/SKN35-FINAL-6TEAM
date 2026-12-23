"""전용 Pod의 /workspace에서 세션과 분리한 작업 한 건을 실행하고 자기 Pod만 정지한다."""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from http.client import HTTPSConnection
from pathlib import Path


def stop():
    pod = os.environ["RUNPOD_POD_ID"]
    token = os.environ["RUNPOD_API_KEY"]
    if not re.fullmatch("[a-zA-Z0-9_-]+", pod) or not token:
        raise ValueError("Pod 인증 환경 미확인")
    for _ in range(3):
        conn = HTTPSConnection("api.runpod.io", timeout=15)
        try:
            conn.request(
                "POST",
                f"/v2/pods/{pod}/action",
                body=b'{"action":"stop"}',
                headers={
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                },
            )
            if conn.getresponse().status in (200, 202, 204):
                return
        except OSError:
            pass
        finally:
            conn.close()
        time.sleep(10)
    raise RuntimeError("자동 정지 실패. 공급자 예약 정지 시각 확인 필요")


def state(name, **values):
    tmp = Path("status.tmp")
    tmp.write_text(
        json.dumps(
            {"state": name, "time": int(time.time()), "pid": os.getpid(), **values}
        )
        + "\n"
    )
    tmp.replace("status.json")


def launch(command, deadline):
    if not command or deadline <= time.time() or deadline > time.time() + 21600:
        raise ValueError("작업 명령과 6시간 이내 정지 시각 필요")
    if (
        not Path.cwd().is_relative_to("/workspace")
        or not os.environ.get("RUNPOD_POD_ID")
        or not os.environ.get("RUNPOD_API_KEY")
    ):
        raise RuntimeError("전용 Pod의 /workspace에서만 실행")
    with open("job.lock", "a") as lock, open("job.log", "a") as log:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (
            Path("status.json").exists()
            and json.loads(Path("status.json").read_text())["state"] == "verified"
        ):
            raise RuntimeError("이미 완료한 작업")
        child = subprocess.Popen(
            [sys.executable, "-B", __file__, "worker", str(deadline), *command],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            pass_fds=(lock.fileno(),),
        )
        print("DETACHED", child.pid, flush=True)


def worker(command, deadline):
    state("running", deadline=deadline)
    try:
        env = os.environ.copy()
        env.pop("RUNPOD_API_KEY", None)
        result = subprocess.run(
            command, env=env, timeout=max(1, deadline - time.time()), check=False
        )
        code = result.returncode
    except subprocess.TimeoutExpired:
        code = 124
    except OSError:
        code = 127
    state("verified" if code == 0 else "failed", code=code)
    os.sync()
    # 수집기가 먼저 정지할 수 있다. 접속이 끊겨도 무기한 GPU를 점유하지 않는다.
    time.sleep(max(0, min(300 if code == 0 else 120, deadline - time.time())))
    stop()
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("start", "worker"))
    parser.add_argument("deadline", type=int)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    os.umask(0o077)
    if args.mode == "start":
        launch(args.command, args.deadline)
    else:
        sys.exit(worker(args.command, args.deadline))
