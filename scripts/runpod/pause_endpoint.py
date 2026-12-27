"""상담 유입을 차단한 뒤 점검용으로만 사용한다. 기본 실행은 읽기 전용이다."""

import argparse
import json
import re
import time
from http.client import HTTPException, HTTPSConnection
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONTROL = "api.runpod.io"


def request(key, host, path, patch=None):
    conn = HTTPSConnection(host, timeout=20)
    try:
        conn.request(
            "GET" if patch is None else "PATCH",
            path,
            body=None if patch is None else json.dumps(patch),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(
                f"RunPod 응답 오류 (HTTP {response.status}). 콘솔을 확인하세요."
            )
        return json.load(response)
    finally:
        conn.close()


def check_idle(key, endpoint):
    health = request(key, "api.runpod.ai", f"/v2/{endpoint}/health")
    if any(health["jobs"][name] != 0 for name in ("inQueue", "inProgress")):
        raise ValueError("대기 또는 실행 중인 작업이 있습니다.")
    workers = request(key, CONTROL, f"/v2/serverless/{endpoint}/workers")
    if (
        any(
            state[name] != 0
            for state in (health["workers"], workers["summary"])
            for name in ("running", "initializing", "unhealthy")
        )
        or workers["summary"]["total"] != len(workers["workers"])
        or any(
            worker["isStale"] or worker["status"] not in ("IDLE", "THROTTLED")
            for worker in workers["workers"]
        )
    ):
        raise ValueError("워커가 아직 종료되지 않았거나 상태를 확인할 수 없습니다.")
    return health["jobs"]


def pause_endpoint(key, endpoint, *, pause=False):
    if not re.fullmatch(r"[!-~]+", key or "") or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,64}", endpoint
    ):
        raise ValueError("RUNPOD_API_KEY와 엔드포인트 ID를 확인하세요.")
    path = f"/v2/serverless/{endpoint}"
    expected = json.loads((HERE / "endpoint.example.json").read_text())
    config = request(key, CONTROL, path)
    if (
        config["id"] != endpoint
        or config["name"] != expected["name"]
        or config["type"] != "QUEUE"
        or any(config["workers"][k] != v for k, v in expected["workers"].items())
    ):
        raise ValueError("상담용 엔드포인트와 운영 설정이 일치하지 않습니다.")
    # 일시적으로 대기열이 비어도 결과 전송이나 다음 작업 조회가 끝나지 않았을 수 있다.
    before = check_idle(key, endpoint)
    time.sleep(config["workers"]["idleTimeout"])
    if check_idle(key, endpoint) != before:
        raise ValueError("점검 중 작업 수가 바뀌었습니다. 신규 요청 차단을 확인하세요.")
    if pause:
        result = request(key, CONTROL, path, {"workers": {"max": 0}})
        if result["id"] != endpoint or result["workers"]["max"] != 0:
            raise ValueError("중지 여부를 RunPod 콘솔에서 확인하세요.")


if __name__ == "__main__":
    from dotenv import dotenv_values

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", help="상담용 엔드포인트 ID")
    parser.add_argument(
        "--pause", action="store_true", help="점검을 위해 최대 워커를 0으로 변경"
    )
    args = parser.parse_args()
    key = dotenv_values(HERE.parents[1] / ".env", interpolate=False).get(
        "RUNPOD_API_KEY"
    )
    try:
        pause_endpoint(key, args.endpoint, pause=args.pause)
    except (ValueError, KeyError, TypeError, OSError, HTTPException) as exc:
        raise SystemExit(f"점검 실패 · {exc}") from None
    print(
        "최대 워커 0대 적용 완료"
        if args.pause
        else "유휴 상태 확인 완료 · 설정 변경 없음"
    )
