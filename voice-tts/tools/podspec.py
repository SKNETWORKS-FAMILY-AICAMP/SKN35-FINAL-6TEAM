"""RunPod 파드를 만들 때 넣을 요청 본문(JSON)을 찍습니다.

모든 파드는 켜지자마자 스스로 지우는 감시부터 띄우고, 그다음에 BOOT 명령을 돌립니다.

- 감시는 /workspace/.deadline(유닉스 초)을 20초마다 읽고, 그 시각이 지나면 파드를 지웁니다.
- 시각을 늘리려면 파드 안에서 그 파일을 새 값으로 바꿉니다. 그래도 HARD_MIN(켠 때부터 분)을 넘지는 못합니다.
- 파일이 비었거나 숫자가 아니면 바로 지웁니다. 감시가 멈추는 쪽보다 파드가 지워지는 쪽이 낫습니다.
- 노트북이 파일 창구로 in/SHUTDOWN 을 올리면(transfer.py close) 20초 안에 지웁니다. 결과를 다 받은 뒤에 씁니다.
- 감시와 따로 도는 두 번째 타이머가 HARD_MIN 1분 뒤에 한 번 더 지웁니다. 감시 루프가 죽어도 상한은 지킵니다.
- 지울 때는 `runpodctl remove pod` 에 이어 파드 전용 키로 GraphQL podTerminate 를 한 번 더 보냅니다.
  파드 전용 키는 그 파드만 읽고 지울 수 있습니다. 계정 전체를 묻는 `runpodctl get pod` 는 이 키로 Unauthorized 가 납니다.
- 켜자마자 그 키로 자기 파드를 읽어 보고 결과를 out/logs/guard.txt 와 status.jsonl(step guard)에 남깁니다.
  fail 이면 파드가 스스로 지우지 못할 수 있으니 MCP 로 바로 지웁니다.
- BOOT 가 실패해도 컨테이너는 `sleep infinity` 로 살아 있어서 감시가 계속 돕니다.

    python voice-tts/tools/podspec.py filewindow --name voice-xfer --sha <커밋> --token-file <파일> --cpu cpu3c
    python voice-tts/tools/podspec.py job --name voice-bakeoff --sha <커밋> --token-file <파일>
        --script voice-tts/bakeoff/pod_bakeoff.sh --gpu "NVIDIA RTX A5000" --min-cuda 12.8 --disk 80
        (한 줄로 이어서 친다)

job 은 파일 창구를 먼저 띄우고, 팀 저장소의 voice-tts 폴더만 그 커밋으로 받은 뒤(희소 체크아웃) --script 를 돌립니다.
파일 창구 토큰은 sha256 만 FILE_TOKEN_SHA256 으로 넘깁니다. 원문은 --token-file 에만 있습니다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

REPO_RAW = "https://raw.githubusercontent.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM"
REPO_GIT = "https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM.git"

START = r"""W=${WORKSPACE_DIR:-/workspace}
mkdir -p "$W/out/in" "$W/out/logs"
D="$W/.deadline"
NOW=$(date +%s)
H=$((NOW + ${HARD_MIN:-40} * 60))
[ -s "$D" ] || echo $((NOW + ${LIFE_MIN:-20} * 60)) > "$D"
cat > "$W/podkey.py" <<'EOF'
import json, os, sys, urllib.request
pod = os.environ.get("RUNPOD_POD_ID", "")
check = sys.argv[1:] == ["check"]
if check:
    query = 'query { pod(input: {podId: "%s"}) { id desiredStatus } }' % pod
else:
    query = 'mutation { podTerminate(input: {podId: "%s"}) }' % pod
url = os.environ.get("RUNPOD_GRAPHQL_URL", "https://api.runpod.io/graphql")
headers = {"Content-Type": "application/json", "User-Agent": "buildwise-voice-guard/1",
           "Authorization": "Bearer " + os.environ.get("RUNPOD_API_KEY", "")}
request = urllib.request.Request(url, data=json.dumps({"query": query}).encode(), headers=headers)
try:
    body = urllib.request.urlopen(request, timeout=30).read().decode()
except Exception as exc:
    print("fail", getattr(exc, "code", type(exc).__name__))
    sys.exit(1)
ok = bool(pod) and '"errors"' not in body and (not check or pod in body)
print("ok" if ok else "fail", body[:200])
sys.exit(0 if ok else 1)
EOF
kill_pod() {
  echo "$(date -u +%FT%TZ) $1" >> "$W/watchdog.log"
  runpodctl remove pod "${RUNPOD_POD_ID:-}" >> "$W/watchdog.log" 2>&1
  python3 "$W/podkey.py" >> "$W/watchdog.log" 2>&1
}
(
  while :; do
    n=$(date +%s); d=$(cat "$D" 2>/dev/null)
    case "$d" in ''|*[!0-9]*) d=0;; esac
    [ "$d" -gt "$H" ] && d=$H
    [ -e "$W/out/in/SHUTDOWN" ] && d=0
    [ "$n" -ge "$d" ] && kill_pod "deadline $d reached"
    sleep 20
  done
) &
(
  sleep $((H - NOW + 60))
  while :; do kill_pod "hard limit, second timer"; sleep 60; done
) &
(
  G=fail
  for i in 1 2 3; do
    python3 "$W/podkey.py" check > "$W/out/logs/guard.txt" 2>&1 && { G=ok; break; }
    sleep 5
  done
  printf '{"t":"%s","step":"guard","state":"%s"}\n' "$(date -u +%FT%TZ)" "$G" >> "$W/out/status.jsonl"
) &
bash -c "$BOOT" > "$W/boot.log" 2>&1
echo "boot exited $?" >> "$W/boot.log"
sleep infinity
"""


def fetch_window(sha: str) -> str:
    source = f"{REPO_RAW}/{sha}/voice-tts/pod/filewindow.py"
    fetch = f"import urllib.request as u; u.urlretrieve('{source}', '/workspace/filewindow.py')"
    return f'python3 -c "{fetch}"'


def filewindow_boot(sha: str) -> str:
    return f"{fetch_window(sha)} && exec python3 /workspace/filewindow.py --root /workspace/out --port 8000"


def job_boot(sha: str, script: str) -> str:
    if not script.startswith("voice-tts/") or ".." in script or " " in script:
        raise SystemExit("--script 는 voice-tts/ 아래 경로여야 합니다.")
    steps = [
        "mkdir -p /workspace/out/logs /workspace/repo",
        fetch_window(sha),
        "(nohup python3 /workspace/filewindow.py --root /workspace/out --port 8000"
        " > /workspace/out/logs/filewindow.log 2>&1 &)",
        "cd /workspace/repo",
        "git init -q",
        f"git remote add origin {REPO_GIT}",
        "git config core.sparseCheckout true",
        "echo voice-tts/ > .git/info/sparse-checkout",
        f"git fetch -q --depth 1 --filter=blob:none origin {sha}",
        "git checkout -q FETCH_HEAD",
        f"exec bash {script}",
    ]
    return " && ".join(steps)


def body(args: argparse.Namespace) -> dict:
    token = args.token_file.read_text(encoding="utf-8").strip()
    if len(token) < 32:
        raise SystemExit("토큰은 32자 이상이어야 합니다.")
    if args.role == "filewindow":
        boot = filewindow_boot(args.sha)
    elif args.role == "job":
        if not args.script:
            raise SystemExit("job 은 --script 로 돌릴 파일을 주세요.")
        boot = job_boot(args.sha, args.script)
    else:
        boot = args.boot
    if not boot:
        raise SystemExit("custom 은 --boot 로 명령을 주세요.")
    spec: dict = {
        "name": args.name,
        "image": args.image,
        "cloud": args.cloud,
        "ports": ["8000/http"],
        "disk": args.disk,
        "env": {
            # 원문은 노트북 파일에만 둔다. 파드를 만드는 요청 본문에는 해시만 남는다.
            "FILE_TOKEN_SHA256": hashlib.sha256(token.encode()).hexdigest(),
            "LIFE_MIN": str(args.life_min),
            "HARD_MIN": str(args.hard_min),
            "BOOT": boot,
        },
        "entrypoint": ["/bin/bash", "-c"],
        "cmd": [START],
    }
    if not args.name.startswith("voice-"):
        raise SystemExit("파드 이름은 voice- 로 시작해야 합니다.")
    if args.cpu:
        spec["cpu"] = {"id": args.cpu, "vcpuCount": args.vcpu}
    else:
        spec["gpu"] = {"id": args.gpu, "count": 1}
        if args.min_cuda:
            spec["gpu"]["minCudaVersion"] = args.min_cuda
    if args.data_center:
        spec["dataCenterIds"] = args.data_center
    return spec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("role", choices=["filewindow", "job", "custom"])
    parser.add_argument("--name", required=True)
    parser.add_argument("--sha", required=True, help="voice-tts 코드를 받을 팀 저장소 커밋")
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--boot", help="custom 일 때 감시 다음에 돌릴 명령")
    parser.add_argument("--script", help="job 일 때 돌릴 저장소 안 파일(voice-tts/...)")
    parser.add_argument("--image", default="python:3.12-slim")
    parser.add_argument("--cloud", default="SECURE", choices=["SECURE", "COMMUNITY"])
    parser.add_argument("--cpu")
    parser.add_argument("--vcpu", type=int, default=2)
    parser.add_argument("--gpu")
    parser.add_argument("--min-cuda", help="호스트가 지원해야 하는 가장 낮은 CUDA 버전(예: 12.8)")
    parser.add_argument("--disk", type=int, default=10)
    parser.add_argument("--life-min", type=int, default=20)
    parser.add_argument("--hard-min", type=int, default=40)
    parser.add_argument("--data-center", action="append")
    args = parser.parse_args(argv)
    if bool(args.cpu) == bool(args.gpu):
        parser.error("--cpu 와 --gpu 가운데 하나만 줍니다.")
    if args.life_min > args.hard_min:
        parser.error("--life-min 은 --hard-min 보다 클 수 없습니다.")
    print(json.dumps(body(args), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
