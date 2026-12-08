"""RunPod 파드를 만들 때 넣을 요청 본문(JSON)을 찍습니다.

모든 파드는 켜지자마자 스스로 지우는 감시부터 띄우고, 그다음에 BOOT 명령을 돌립니다.

- 감시는 /workspace/.deadline(유닉스 초)을 20초마다 읽고, 그 시각이 지나면 `runpodctl remove pod` 를 부릅니다.
- 시각을 늘리려면 파드 안에서 그 파일을 새 값으로 바꿉니다. 그래도 HARD_MIN(켠 때부터 분)을 넘지는 못합니다.
- 파일이 비었거나 숫자가 아니면 바로 지웁니다. 감시가 멈추는 쪽보다 파드가 지워지는 쪽이 낫습니다.
- BOOT 가 실패해도 컨테이너는 `sleep infinity` 로 살아 있어서 감시가 계속 돕니다.

    python voice-tts/tools/podspec.py filewindow --name voice-xfer --sha <커밋> --token-file <파일> --cpu cpu3c
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO_RAW = "https://raw.githubusercontent.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM"

START = r"""W=${WORKSPACE_DIR:-/workspace}
mkdir -p "$W/out"
D="$W/.deadline"
NOW=$(date +%s)
H=$((NOW + ${HARD_MIN:-40} * 60))
[ -s "$D" ] || echo $((NOW + ${LIFE_MIN:-20} * 60)) > "$D"
(
  while :; do
    n=$(date +%s); d=$(cat "$D" 2>/dev/null)
    case "$d" in ''|*[!0-9]*) d=0;; esac
    [ "$d" -gt "$H" ] && d=$H
    if [ "$n" -ge "$d" ]; then
      echo "$(date -u +%FT%TZ) deadline $d reached" >> "$W/watchdog.log"
      runpodctl remove pod "${RUNPOD_POD_ID:-}" >> "$W/watchdog.log" 2>&1
    fi
    sleep 20
  done
) &
bash -c "$BOOT" > "$W/boot.log" 2>&1
echo "boot exited $?" >> "$W/boot.log"
sleep infinity
"""


def filewindow_boot(sha: str) -> str:
    source = f"{REPO_RAW}/{sha}/voice-tts/pod/filewindow.py"
    fetch = f"import urllib.request as u; u.urlretrieve('{source}', '/workspace/filewindow.py')"
    return f'python3 -c "{fetch}" && exec python3 /workspace/filewindow.py --root /workspace/out --port 8000'


def body(args: argparse.Namespace) -> dict:
    token = args.token_file.read_text(encoding="utf-8").strip()
    if len(token) < 32:
        raise SystemExit("토큰은 32자 이상이어야 합니다.")
    boot = filewindow_boot(args.sha) if args.role == "filewindow" else args.boot
    if not boot:
        raise SystemExit("filewindow 가 아니면 --boot 로 명령을 주세요.")
    spec: dict = {
        "name": args.name,
        "image": args.image,
        "cloud": args.cloud,
        "ports": ["8000/http"],
        "disk": args.disk,
        "env": {
            "FILE_TOKEN": token,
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
    if args.data_center:
        spec["dataCenterIds"] = args.data_center
    return spec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("role", choices=["filewindow", "custom"])
    parser.add_argument("--name", required=True)
    parser.add_argument("--sha", required=True, help="voice-tts 코드를 받을 팀 저장소 커밋")
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--boot", help="custom 일 때 감시 다음에 돌릴 명령")
    parser.add_argument("--image", default="python:3.12-slim")
    parser.add_argument("--cloud", default="SECURE", choices=["SECURE", "COMMUNITY"])
    parser.add_argument("--cpu")
    parser.add_argument("--vcpu", type=int, default=2)
    parser.add_argument("--gpu")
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
